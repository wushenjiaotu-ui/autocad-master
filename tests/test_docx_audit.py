"""Word DOCX & PDF audit tests: OMML precision whitelist, ZERO_OMML_EQUATIONS, shaded header, leaks & BLANK_PAGE."""
from __future__ import annotations

from pathlib import Path

from docx import Document
from docx.oxml import parse_xml
from docx.oxml.ns import nsdecls
import pymupdf


def _save(doc: Document, path: Path) -> Path:
    doc.save(str(path))
    return path


def test_native_omml_equation_passes(tmp_path: Path):
    doc = Document()
    p = doc.add_paragraph("主梁跨中弯矩设计值：")
    p._p.append(parse_xml(
        f'<m:oMath {nsdecls("m", "w")}><m:r><m:t>M = qL^2 / 8</m:t></m:r></m:oMath>'
    ))
    doc.add_paragraph("经核算，选用 HRB400 级钢筋，截面满足承载力与裂缝宽度要求。")
    path = _save(doc, tmp_path / "native.docx")
    from doc_table_qa import audit_docx

    r = audit_docx(path)
    assert r["ok"] is True, r
    assert r["omml_equations"] == 1 and r["has_native_omml"] is True
    assert r["non_native_formula_suspects"] == []
    assert r["stale_dimension_hits"] == [] and r["forbidden_word_hits"] == []


def test_fake_formula_with_superscript_runs_fails(tmp_path: Path):
    doc = Document()
    p = doc.add_paragraph()
    p.add_run("M = qL")
    sup = p.add_run("2")
    sup.font.superscript = True
    p.add_run("/8")
    doc.add_paragraph("以上为采用普通文本和上标拼出的假公式。")
    path = _save(doc, tmp_path / "fake.docx")
    from doc_table_qa import audit_docx

    r = audit_docx(path)
    assert r["ok"] is False
    assert r["omml_equations"] == 0 and r["has_native_omml"] is False
    assert len(r["non_native_formula_suspects"]) >= 1
    s = r["non_native_formula_suspects"][0]
    assert "M = qL2/8" in s["text"].replace(" ", "") or "M = qL" in s["text"]
    assert s["script_runs"] >= 1
    assert any(i["code"] == "NON_NATIVE_FORMULA" for i in r["issues"])
    assert any(w.get("code") == "no_native_omml" for w in r["warnings"])


def test_whitelist_citations_units_and_bare_inline_subscripts(tmp_path: Path):
    doc = Document()
    p = doc.add_paragraph("依据规范")
    r_ref = p.add_run("[1-3]")
    r_ref.font.superscript = True
    p.add_run("，面积 A = 12 m")
    s1 = p.add_run("2")
    s1.font.superscript = True
    p.add_run("，惯性矩为 3.5×10")
    s2 = p.add_run("6")
    s2.font.superscript = True
    p.add_run(" mm")
    s3 = p.add_run("4")
    s3.font.superscript = True
    p.add_run("，满足构造要求。")
    p_var = doc.add_paragraph("其中 f")
    r_sub = p_var.add_run("y")
    r_sub.font.subscript = True
    p_var.add_run(" 表示钢筋抗拉强度设计值，L")
    r_sub2 = p_var.add_run("0")
    r_sub2.font.subscript = True
    p_var.add_run(" 表示计算跨度。")
    path = _save(doc, tmp_path / "whitelist.docx")
    from doc_table_qa import audit_docx

    r = audit_docx(path)
    assert r["ok"] is True, r
    assert r["non_native_formula_suspects"] == [], r["non_native_formula_suspects"]
    assert len(r["inline_script_info"]) == 1


def test_zero_omml_shaded_header_local_path_and_process_word_leaks(tmp_path: Path):
    doc = Document()
    doc.add_paragraph("M = qL / 8 = 90 kN·m")
    doc.add_paragraph("V = qL / 2 = 60 kN")
    doc.add_paragraph("sigma = N / A <= 215 MPa")
    doc.add_paragraph(r"参考目录 C:\Users\demo\project\calc.docx，按用户要求整理，详见交接文档。")
    tbl = doc.add_table(rows=2, cols=2)
    tbl.cell(0, 0).text = "构件"
    tbl.cell(0, 0)._tc.get_or_add_tcPr().append(parse_xml(f'<w:shd {nsdecls("w")} w:fill="D9E1F2"/>'))
    path = _save(doc, tmp_path / "leaks.docx")
    from doc_table_qa import audit_docx

    r = audit_docx(path)
    codes = {i["code"] for i in r["issues"]}
    wcodes = {w["code"] for w in r["warnings"]}
    assert r["ok"] is False
    assert "ZERO_OMML_EQUATIONS" in codes
    assert "LOCAL_PATH_LEAK" in codes
    assert "PROCESS_WORD_LEAK" in codes
    assert "SHADED_TABLE_HEADER" in wcodes


def test_stale_dimensions_tokens_and_forbidden_words(tmp_path: Path):
    doc = Document()
    doc.add_paragraph("说明：旧尺寸 250×500 仍残留在说明表中，暂填后待补完整。")
    doc.add_paragraph("按旧稿计，梁截面高度取 600 mm，旧配筋详表见附录。")
    doc.add_paragraph("正常结论段落：计算结果满足规范要求，面层做法见建筑专业图纸。")
    path = _save(doc, tmp_path / "stale.docx")
    from doc_table_qa import audit_docx

    r = audit_docx(path, stale_tokens=["250×500", "旧配筋"])
    assert r["ok"] is False
    assert any("旧尺寸" in h["matched"] for h in r["stale_dimension_hits"]), r["stale_dimension_hits"]
    tokens = {h["token"] for h in r["stale_token_hits"]}
    assert "250×500" in tokens and "旧配筋" in tokens
    rules = {h["rule"] for h in r["forbidden_word_hits"]}
    assert "draft_provenance" in rules and "todo_or_draft" in rules
    assert any(i["code"] == "STALE_DIMENSION" for i in r["issues"])
    assert any(i["code"] == "FORBIDDEN_WORD" for i in r["issues"])


def test_clean_plain_docx_passes_with_omml_warning(tmp_path: Path):
    doc = Document()
    doc.add_paragraph("计算说明：本页汇总荷载取值依据，详见结构设计总说明及计算书正文。")
    path = _save(doc, tmp_path / "clean.docx")
    from doc_table_qa import audit_docx

    r = audit_docx(path)
    assert r["ok"] is True, r
    assert r["has_native_omml"] is False and r["omml_equations"] == 0
    assert any(w.get("code") == "no_native_omml" for w in r["warnings"])


def test_pdf_header_footer_only_blank_page_and_joint_cli(tmp_path: Path, py_script):
    doc = Document()
    doc.add_paragraph("计算说明：本页汇总荷载取值依据，详见结构设计总说明。")
    docx_p = _save(doc, tmp_path / "clean.docx")

    pdf_p = tmp_path / "report.pdf"
    pdf = pymupdf.open()
    pg1 = pdf.new_page(width=595, height=842)
    pg1.insert_text((72, 200), "Chapter 1: Summary\nAll checks verified.", fontsize=12)
    pg2 = pdf.new_page(width=595, height=842)  # Header + footer only -> BLANK_PAGE
    pg2.insert_text((72, 40), "Header Running Title", fontsize=9)
    pg2.draw_line((72, 52), (523, 52))
    pg2.insert_text((270, 810), "- 2 -", fontsize=9)
    pdf.save(str(pdf_p))
    pdf.close()

    from doc_table_qa import structure_audit

    with pymupdf.open(str(pdf_p)) as pd_doc:
        sa = structure_audit(pd_doc)
        assert sa["ok"] is False and sa["blank_pages"] == [2], sa
        assert sa["blank_page_details"][0]["code"] == "BLANK_PAGE"

    proc, data = py_script("doc_table_qa.py", "audit-docx", docx_p, "--pdf", pdf_p)
    assert proc.returncode == 1 and data is not None and data["ok"] is False
    assert any(i["code"] == "BLANK_PAGE" for i in data["issues"]), data


def test_cli_audit_docx_exit_codes_and_stale_token(tmp_path: Path, py_script):
    doc = Document()
    p = doc.add_paragraph()
    p.add_run("M = qL")
    sup = p.add_run("2")
    sup.font.superscript = True
    p.add_run("/8")
    doc.save(str(tmp_path / "fake.docx"))
    proc, data = py_script("doc_table_qa.py", "audit-docx", tmp_path / "fake.docx")
    assert proc.returncode == 1 and data is not None and data["ok"] is False

    doc2 = Document()
    p2 = doc2.add_paragraph("主梁弯矩：")
    p2._p.append(parse_xml(
        f'<m:oMath {nsdecls("m", "w")}><m:r><m:t>M=qL^2/8</m:t></m:r></m:oMath>'
    ))
    doc2.save(str(tmp_path / "ok.docx"))
    proc2, data2 = py_script("doc_table_qa.py", "audit-docx", tmp_path / "ok.docx")
    assert proc2.returncode == 0 and data2 is not None and data2["ok"] is True

    doc3 = Document()
    doc3.add_paragraph("计算结果：原梁高 600 mm 改为 700 mm，旧值 600 仍出现在备注明细中。")
    doc3.save(str(tmp_path / "stale.docx"))
    proc3, data3 = py_script("doc_table_qa.py", "audit-docx", tmp_path / "stale.docx", "--stale-token", "600")
    assert proc3.returncode == 1 and data3["ok"] is False
    assert any(h["token"] == "600" for h in data3["stale_token_hits"])
