#!/usr/bin/env python3
"""Reproducible v4.1 Before-vs-After QA & Helper Comparison Runner.

Runs three fully synthetic, anonymized engineering scenarios against the real
v4.1 modules (`cad_bridge`, `dxf_deep_audit`, `cad_layout_helper`,
`gb50010_helper`, `doc_table_qa`, `docx_math_helper`) and writes structured
evidence to `comparison_results.json`.

Usage:
    python -B run_cases.py --work-dir <temp_dir>
"""

from __future__ import annotations

import argparse
import copy
import json
import sys
import tempfile
from pathlib import Path
from typing import Any

sys.dont_write_bytecode = True

REPO_ROOT = Path(__file__).resolve().parents[2]
SCRIPTS_DIR = REPO_ROOT / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import ezdxf  # noqa: E402
import pymupdf  # noqa: E402
from docx import Document  # noqa: E402
from docx.oxml import OxmlElement  # noqa: E402
from docx.oxml.ns import qn  # noqa: E402

import cad_bridge  # noqa: E402
import cad_layout_helper  # noqa: E402
import doc_table_qa  # noqa: E402
import docx_math_helper  # noqa: E402
import gb50010_helper  # noqa: E402


def _add_border_and_layers(doc: Any) -> None:
    """Create standard A3L closed borders (25,10)-(410,287) and GB structural layers."""
    msp = doc.modelspace()
    for name, color in [
        ("图框", 7),
        ("结构轮廓_粗", 7),
        ("节点板", 3),
        ("混凝土填充", 8),
        ("尺寸标注", 2),
        ("文字标注", 7),
        ("虚线_不可见", 8),
    ]:
        if name not in doc.layers:
            doc.layers.add(name, color=color)
    if "GB_TEXT" not in doc.styles:
        st = doc.styles.add("GB_TEXT", font="simsun.ttc")
        st.set_extended_font_data(family="SimSun")
    # Closed outer + inner A3L borders
    msp.add_lwpolyline(
        [(0, 0), (420, 0), (420, 297), (0, 297)],
        close=True,
        dxfattribs={"layer": "图框"},
    )
    msp.add_lwpolyline(
        [(25, 10), (410, 10), (410, 287), (25, 287)],
        close=True,
        dxfattribs={"layer": "图框"},
    )


def run_case1_dxf_audit(work_dir: Path) -> dict[str, Any]:
    """Case 1: Non-invasive DXF deep audit (Before buggy vs After clean)."""
    # --- BEFORE: buggy drawing reproducing real field defects ---
    before_path = work_dir / "case1_before_node.dxf"
    doc_b = ezdxf.new("R2018")
    _add_border_and_layers(doc_b)
    msp_b = doc_b.modelspace()

    # 1) Gusset plate + two steel members with only 0.32 mm paper gap (6.4 mm at 1:20)
    msp_b.add_lwpolyline(
        [(90, 95), (210, 95), (210, 175), (90, 175)],
        close=True,
        dxfattribs={"layer": "节点板"},
    )
    msp_b.add_lwpolyline(
        [(60, 145), (150, 145), (150, 165), (60, 165)],
        close=True,
        dxfattribs={"layer": "结构轮廓_粗"},
    )
    msp_b.add_lwpolyline(
        [(150.32, 145), (235, 145), (235, 165), (150.32, 165)],
        close=True,
        dxfattribs={"layer": "结构轮廓_粗"},
    )
    # 2) Concrete pier HATCH penetrated by steel member line
    hatch = msp_b.add_hatch(color=8, dxfattribs={"layer": "混凝土填充"})
    hatch.paths.add_polyline_path(
        [(70, 45), (225, 45), (225, 85), (70, 85)], is_closed=True
    )
    msp_b.add_line((110, 95), (185, 62), dxfattribs={"layer": "结构轮廓_粗"})

    # 3) Missing *D* anonymous geometry block on DIMENSION (invisible in AutoCAD)
    dim_b = msp_b.add_linear_dim(
        base=(150, 195), p1=(90, 175), p2=(210, 175), dxfattribs={"layer": "尺寸标注"}
    )
    dim_b.render()
    blk_name = dim_b.dimension.dxf.get("geometry", "")
    if blk_name and blk_name in doc_b.blocks:
        doc_b.blocks.delete_block(blk_name, safe=False)

    # 4) Full-width Chinese text colliding right inner border (x=410) under 1.40x TTF width
    msp_b.add_text(
        "节点板（屋脊上弦双面角焊缝大样说明）",
        dxfattribs={"layer": "文字标注", "style": "GB_TEXT", "height": 4.2, "insert": (328, 225)},
    )
    # 5) Engineering lint + duplicate legend symbol
    msp_b.add_circle((55, 227), radius=1.8, dxfattribs={"layer": "文字标注"})
    msp_b.add_text(
        "● 焊缝 hf=8 详见 spec_v2.json (Mr_neg 二轮返工)",
        dxfattribs={"layer": "文字标注", "style": "GB_TEXT", "height": 3.5, "insert": (60, 225)},
    )
    doc_b.saveas(before_path)
    res_before = cad_bridge.inspect_drawing(before_path, scale=20.0)

    # --- AFTER: clean drawing via merge_dxf_panels + occlusion clipping + >=20mm gap ---
    panel_doc = ezdxf.new("R2018")
    for name, color in [
        ("结构轮廓_粗", 7),
        ("节点板", 3),
        ("混凝土填充", 8),
        ("尺寸标注", 2),
        ("文字标注", 7),
        ("虚线_不可见", 8),
    ]:
        if name not in panel_doc.layers:
            panel_doc.layers.add(name, color=color)
    pmsp = panel_doc.modelspace()

    # Foreground members (24 mm real gap = 1.20 mm paper gap at 1:20)
    m1 = [(60, 145), (149.4, 145), (149.4, 165), (60, 165)]
    m2 = [(150.6, 145), (235, 145), (235, 165), (150.6, 165)]
    gusset = [(90, 95), (210, 95), (210, 175), (90, 175)]
    cad_layout_helper.draw_occluded_polygon(
        pmsp,
        gusset,
        [m1, m2],
        visible_layer="节点板",
        hidden_layer="虚线_不可见",
        draw_hidden=True,
    )
    pmsp.add_lwpolyline(m1, close=True, dxfattribs={"layer": "结构轮廓_粗"})
    pmsp.add_lwpolyline(m2, close=True, dxfattribs={"layer": "结构轮廓_粗"})
    # Concrete pier cleanly below steel baseplate (no penetration)
    hatch_a = pmsp.add_hatch(color=8, dxfattribs={"layer": "混凝土填充"})
    hatch_a.paths.add_polyline_path(
        [(70, 45), (225, 45), (225, 85), (70, 85)], is_closed=True
    )
    pmsp.add_lwpolyline(
        [(75, 86.2), (220, 86.2), (220, 93.4), (75, 93.4)],
        close=True,
        dxfattribs={"layer": "结构轮廓_粗"},
    )
    dim_a = pmsp.add_linear_dim(
        base=(150, 198), p1=(90, 175), p2=(210, 175), dxfattribs={"layer": "尺寸标注"}
    )
    dim_a.render()

    after_path = work_dir / "case1_after_node.dxf"
    doc_a = ezdxf.new("R2018")
    _add_border_and_layers(doc_a)
    cad_layout_helper.merge_dxf_panels(
        doc_a,
        [{"doc": panel_doc, "block_name": "NODE_DETAIL_PANEL", "insert": (0.0, 0.0)}],
        ensure_dims=True,
    )
    msp_a = doc_a.modelspace()
    msp_a.add_text(
        "上弦节点详图 1:20",
        dxfattribs={"layer": "文字标注", "style": "GB_TEXT", "height": 4.2, "insert": (105, 226)},
    )
    msp_a.add_text(
        "说明：角焊缝焊脚尺寸 8 mm，杆端净距 24 mm。",
        dxfattribs={"layer": "文字标注", "style": "GB_TEXT", "height": 3.5, "insert": (45, 250)},
    )
    doc_a.saveas(after_path)
    res_after = cad_bridge.inspect_drawing(after_path, scale=20.0)

    def _summarize(r: dict[str, Any]) -> dict[str, Any]:
        qg = r.get("quality_gates", {})
        return {
            "audit_grade": qg.get("audit_grade"),
            "all_clean": qg.get("all_clean"),
            "drawing_clean": qg.get("drawing_clean"),
            "structure_clean": qg.get("structure_clean"),
            "verified_complete": qg.get("verified_complete"),
            "broken_dimension_blocks": qg.get("broken_dimension_blocks", 0),
            "text_out_of_frame": qg.get("text_out_of_frame", 0),
            "member_clearance_ok": qg.get("member_clearance_ok"),
            "member_clearance_violations": len(qg.get("member_clearance_violations", [])),
            "steel_concrete_penetrations": qg.get("steel_concrete_penetrations", 0),
            "engineering_lint": qg.get("engineering_lint", 0),
            "text_line_collisions": qg.get("text_line_collisions", 0),
            "dimension_count": qg.get("dimension_count", 0),
            "warnings_count": qg.get("warnings_count", 0),
        }

    return {
        "before_dxf": before_path.name,
        "after_dxf": after_path.name,
        "before": _summarize(res_before),
        "after": _summarize(res_after),
    }


def run_case2_rc_layout() -> dict[str, Any]:
    """Case 2: 2D sheet capacity packing + RC bent-up bar single-source sync."""
    # Part A: 2D shelf packing catches 61.5% (<65%) area sheet that physically cannot fit
    crowded_views = [
        {"name": "主梁弯矩包络与配筋立面 1:40", "width": 8400, "height": 4200, "scale": 40, "pad_w": 18, "pad_h": 14},
        {"name": "跨中与支座截面配筋 1:15", "width": 2400, "height": 1800, "scale": 15, "pad_w": 12, "pad_h": 12},
    ]
    cap_before = cad_layout_helper.check_sheet_capacity("A3L", crowded_views, view_gap_mm=8.0)
    cap_sheet1 = cad_layout_helper.check_sheet_capacity("A3L", [crowded_views[0]], view_gap_mm=8.0)
    cap_sheet2 = cad_layout_helper.check_sheet_capacity("A3L", [crowded_views[1]], view_gap_mm=8.0)

    # Part B: RC bent-up bar single-source generation vs total-length-preserving drift
    elev_bar = gb50010_helper.compute_bent_bar_segments(
        x_start_mm=0.0,
        x_end_mm=6600.0,
        y_bot_mm=45.0,
        y_top_mm=565.0,
        bends=[
            {"x_bot_mm": 1150.0, "angle_deg": 45.0, "direction": "left"},
            {"x_bot_mm": 5450.0, "angle_deg": 45.0, "direction": "right"},
        ],
        bar_id="Z2",
        left_hook_mm=180.0,
        right_hook_mm=180.0,
    )
    # Introduce sneaky total-length-preserving segment drift: left top -200 mm, right top +200 mm
    drifted_detail = copy.deepcopy(elev_bar)
    drifted_segs = drifted_detail["segments"]
    # First horizontal top segment is index 1 (after left hook), last horizontal top is -2 (before right hook)
    horiz_top_idxs = [
        i for i, s in enumerate(drifted_segs)
        if abs(s["dy_mm"]) < 1e-6 and abs(s["p1"][1] - 565.0) < 1e-6
    ]
    if len(horiz_top_idxs) >= 2:
        i0, i1 = horiz_top_idxs[0], horiz_top_idxs[-1]
        drifted_segs[i0]["length_mm"] -= 200.0
        drifted_segs[i0]["dx_mm"] -= 200.0
        drifted_segs[i1]["length_mm"] += 200.0
        drifted_segs[i1]["dx_mm"] += 200.0

    sync_before = gb50010_helper.assert_elevation_detail_bar_sync(elev_bar, drifted_detail)
    sync_after = gb50010_helper.assert_elevation_detail_bar_sync(elev_bar, copy.deepcopy(elev_bar))

    return {
        "sheet_capacity": {
            "before_single_a3l": {
                "verdict": cap_before["verdict"],
                "occupancy_ratio": cap_before["occupancy_ratio"],
                "can_pack_2d": cap_before["can_pack_2d"],
                "packing_status": cap_before["packing_status"],
                "warnings": cap_before["warnings"],
            },
            "after_split_sheet1": {
                "verdict": cap_sheet1["verdict"],
                "occupancy_ratio": cap_sheet1["occupancy_ratio"],
                "can_pack_2d": cap_sheet1["can_pack_2d"],
                "packing_positions": cap_sheet1["packing_positions"],
            },
            "after_split_sheet2": {
                "verdict": cap_sheet2["verdict"],
                "occupancy_ratio": cap_sheet2["occupancy_ratio"],
                "can_pack_2d": cap_sheet2["can_pack_2d"],
                "packing_positions": cap_sheet2["packing_positions"],
            },
        },
        "bent_bar_sync": {
            "bar_id": elev_bar["bar_id"],
            "total_length_mm": elev_bar["total_length_mm"],
            "drifted_total_length_mm": round(sum(s["length_mm"] for s in drifted_segs), 2),
            "before_drifted_sync_ok": sync_before["ok"],
            "before_drifted_violation_count": len(sync_before.get("errors", []) or sync_before.get("violations", [])),
            "before_drifted_errors": sync_before.get("errors", []),
            "after_single_source_sync_ok": sync_after["ok"],
            "segments": elev_bar["segments"],
            "points": elev_bar["points"],
        },
    }


def _make_pdf(path: Path, include_blank_page: bool) -> None:
    pdf = pymupdf.open()
    p1 = pdf.new_page(width=595, height=842)
    p1.insert_text((72, 90), "GB 50017 / GB 50010 Structural Calculation Report", fontsize=14)
    p1.insert_text((72, 130), "Section 1: Flexural & Stability Verification Summary", fontsize=11)
    p1.insert_text((72, 160), "All governing checks pass within code limits.", fontsize=10)
    if include_blank_page:
        p2 = pdf.new_page(width=595, height=842)
        # Header and footer page number only -> triggers BLANK_PAGE
        p2.insert_text((72, 32), "Calculation Book Header", fontsize=9)
        p2.insert_text((290, 815), "2", fontsize=9)
    pdf.save(path)
    pdf.close()


def run_case3_docx_pdf_qa(work_dir: Path) -> dict[str, Any]:
    """Case 3: Word OMML + table shading + leak + PDF blank-page dual audit."""
    # --- BEFORE: AI-generated flawed DOCX + blank-page PDF ---
    before_docx = work_dir / "case3_before_report.docx"
    before_pdf = work_dir / "case3_before_report.pdf"
    d_bad = Document()
    d_bad.add_heading("结构计算书（草稿）", level=1)
    # 3 fake superscript equations with 0 OMML
    for lhs, base, sup, rhs in [
        ("σ = N / A = 185.4 N/mm", "", "2", " ≤ f = 215"),
        ("M = q·l", "", "2", " / 8 = 142.6 kN·m"),
        ("φ = 1 - α", "1", "", "·λ = 0.842"),
    ]:
        p = d_bad.add_paragraph()
        p.add_run(lhs)
        if base:
            r_sub = p.add_run(base)
            r_sub.font.subscript = True
        if sup:
            r_sup = p.add_run(sup)
            r_sup.font.superscript = True
        p.add_run(rhs)
    # Shaded blue-gray AI table header
    tbl = d_bad.add_table(rows=2, cols=3)
    headers = ["构件编号", "截面规格", "应力比"]
    for idx, text in enumerate(headers):
        cell = tbl.cell(0, idx)
        cell.text = text
        shd = OxmlElement("w:shd")
        shd.set(qn("w:fill"), "D9E2F3")
        cell._tc.get_or_add_tcPr().append(shd)
    for idx, val in enumerate(["U1", "2L100x10", "0.84"]):
        tbl.cell(1, idx).text = val
    # Local path leak & internal process wording leak
    d_bad.add_paragraph(r"说明：源数据来自 C:\Users\demo\work\calc_draft.py，按用户要求二轮返工暂未闭合。")
    d_bad.save(before_docx)
    _make_pdf(before_pdf, include_blank_page=True)
    res_before = doc_table_qa.audit_docx(before_docx, pdf_path=before_pdf)

    # --- AFTER: Clean native OMML DOCX + white GB table + clean PDF ---
    after_docx = work_dir / "case3_after_report.docx"
    after_pdf = work_dir / "case3_after_report.pdf"
    d_ok = docx_math_helper.init_calc_doc()
    docx_math_helper.add_calc_heading(d_ok, 1, "一、承载力与稳定性验算")
    # Valid citation superscript [1] + engineering unit m^2 (must NOT false-positive!)
    p_ref = d_ok.add_paragraph()
    p_ref.add_run("依据《钢结构设计标准》GB 50017-2017")
    r_cit = p_ref.add_run("[1]")
    r_cit.font.superscript = True
    p_ref.add_run("，楼面均布活荷载取 2.5 kN/m")
    r_u = p_ref.add_run("2")
    r_u.font.superscript = True
    p_ref.add_run("。")
    # 3 real native OMML equations via docx_math_helper
    docx_math_helper.add_numbered_equation(d_ok, r"\sigma = \frac{N}{A_n} = 185.4 \le f = 215", "(1-1)")
    docx_math_helper.add_numbered_equation(d_ok, r"M = \frac{q l^2}{8} = 142.6", "(1-2)")
    docx_math_helper.add_numbered_equation(d_ok, r"\frac{N}{\varphi A} = 192.1 \le f = 215", "(1-3)")
    # Clean white-background GB table
    tbl_ok = d_ok.add_table(rows=2, cols=3)
    for idx, text in enumerate(["构件编号", "截面规格", "应力比"]):
        tbl_ok.cell(0, idx).text = text
    for idx, val in enumerate(["U1", "2L100×10", "0.84"]):
        tbl_ok.cell(1, idx).text = val
    d_ok.save(after_docx)
    _make_pdf(after_pdf, include_blank_page=False)
    res_after = doc_table_qa.audit_docx(after_docx, pdf_path=after_pdf)

    def _summarize(r: dict[str, Any]) -> dict[str, Any]:
        codes: dict[str, int] = {}
        for item in r.get("issues", []):
            code = item.get("code", "UNKNOWN")
            codes[code] = codes.get(code, 0) + 1
        for w in r.get("warnings", []):
            code = w.get("code", "WARN")
            codes[code] = codes.get(code, 0) + 1
        s = r.get("summary", {})
        return {
            "ok": r.get("ok"),
            "omml_equations": s.get("omml_equations", 0),
            "shaded_table_cells": s.get("shaded_table_cells", 0),
            "local_path_hits": s.get("local_path_hits", 0),
            "process_word_hits": s.get("process_word_hits", 0),
            "issue_and_warning_codes": codes,
        }

    return {
        "before": _summarize(res_before),
        "after": _summarize(res_after),
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Run v4.1 Before-vs-After comparison cases.")
    parser.add_argument("--work-dir", default="", help="Optional temp work directory for generated artifacts.")
    parser.add_argument("--out", default="", help="Optional output JSON path.")
    args = parser.parse_args()

    out_path = Path(args.out) if args.out else Path(__file__).resolve().parent / "comparison_results.json"
    if args.work_dir:
        work_dir = Path(args.work_dir)
        work_dir.mkdir(parents=True, exist_ok=True)
        cleanup = False
    else:
        work_dir = Path(tempfile.mkdtemp(prefix="acm_v41_cmp_"))
        cleanup = True

    try:
        payload = {
            "version": "4.1.0",
            "case1_dxf_deep_audit": run_case1_dxf_audit(work_dir),
            "case2_rc_layout_and_bent_bar": run_case2_rc_layout(),
            "case3_docx_pdf_dual_audit": run_case3_docx_pdf_qa(work_dir),
        }
        out_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        print(json.dumps(payload, ensure_ascii=False, indent=2))
    finally:
        if cleanup:
            import shutil

            shutil.rmtree(work_dir, ignore_errors=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
