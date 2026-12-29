#!/usr/bin/env python3
"""docx_math_helper.py — Native editable Word equations (OMML) + generic engineering calculation book helpers.

Dual-engine OMML conversion:
  1. Preferred: Microsoft Office built-in MML2OMML.XSL via lxml (if Office is installed).
  2. Fallback:  Pure-Python `mathml2omml` package (works seamlessly on WPS-only Windows PCs).
"""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Optional

from docx import Document
from docx.enum.table import WD_TABLE_ALIGNMENT, WD_ALIGN_VERTICAL
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Cm, Pt
from latex2mathml.converter import convert as latex_to_mathml
from lxml import etree

KIT_ROOT = Path(__file__).resolve().parent.parent
CONFIG_PATH = KIT_ROOT / "env_config.json"

OMML_NS = "http://schemas.openxmlformats.org/officeDocument/2006/math"

XSL_CANDIDATES = [
    Path(r"C:\Program Files\Microsoft Office\root\Office16\MML2OMML.XSL"),
    Path(r"C:\Program Files (x86)\Microsoft Office\root\Office16\MML2OMML.XSL"),
    Path(r"C:\Program Files\Microsoft Office\Office16\MML2OMML.XSL"),
    Path(r"C:\Program Files (x86)\Microsoft Office\Office16\MML2OMML.XSL"),
    Path(r"C:\Program Files\Microsoft Office\Office15\MML2OMML.XSL"),
    Path(r"C:\Program Files (x86)\Microsoft Office\Office15\MML2OMML.XSL"),
]

_TRANSFORM_CACHE: Optional[etree.XSLT] = None
_XSL_SEARCHED: bool = False


def _find_xsl_path() -> Optional[Path]:
    env_p = os.environ.get("MML2OMML_XSL")
    if env_p and Path(env_p).is_file():
        return Path(env_p)
    if CONFIG_PATH.is_file():
        try:
            cfg = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
            cfg_p = cfg.get("mml2omml_xsl_path", "")
            if cfg_p and Path(cfg_p).is_file():
                return Path(cfg_p)
        except Exception:
            pass
    for path in XSL_CANDIDATES:
        if path.is_file():
            return path
    return None


def _get_xslt() -> Optional[etree.XSLT]:
    global _TRANSFORM_CACHE, _XSL_SEARCHED
    if _XSL_SEARCHED:
        return _TRANSFORM_CACHE
    _XSL_SEARCHED = True
    xsl_path = _find_xsl_path()
    if xsl_path is not None:
        xslt_doc = etree.parse(str(xsl_path))
        _TRANSFORM_CACHE = etree.XSLT(xslt_doc)
    return _TRANSFORM_CACHE


def _convert_via_mathml2omml(mathml_str: str) -> etree._Element:
    """Pure-Python fallback for PCs without Microsoft Office (e.g., WPS Office only)."""
    import mathml2omml  # type: ignore

    omml_str = mathml2omml.convert(mathml_str)
    if "xmlns:m=" not in omml_str:
        omml_str = omml_str.replace("<m:oMath", f'<m:oMath xmlns:m="{OMML_NS}"', 1)
    root = etree.fromstring(omml_str.encode("utf-8"))
    if root.tag == f"{{{OMML_NS}}}oMath":
        return root
    found = root.find(f".//{{{OMML_NS}}}oMath")
    if found is not None:
        return found
    wrapper = etree.Element(f"{{{OMML_NS}}}oMath")
    wrapper.append(root)
    return wrapper


def latex_to_omml(latex_expr: str) -> etree._Element:
    """Convert a LaTeX expression string into a native Word OMML (<m:oMath>) XML element."""
    mathml_str = latex_to_mathml(latex_expr)
    xslt = _get_xslt()
    if xslt is not None:
        tree = etree.fromstring(mathml_str.encode("utf-8"))
        omml_tree = xslt(tree)
        return omml_tree.getroot()
    try:
        return _convert_via_mathml2omml(mathml_str)
    except ImportError as exc:
        raise RuntimeError(
            "Neither Microsoft Office MML2OMML.XSL nor pure-Python `mathml2omml` was found. "
            "Install `pip install mathml2omml` for WPS-compatible native Word equation generation."
        ) from exc


def set_run_fonts(
    run,
    cn_font: str = "宋体",
    en_font: str = "Times New Roman",
    size_pt: float = 12.0,
    bold: bool = False,
) -> None:
    run.font.name = en_font
    run.font.size = Pt(size_pt)
    run.bold = bold
    rpr = run._element.get_or_add_rPr()
    rfonts = rpr.get_or_add_rFonts()
    rfonts.set(qn("w:ascii"), en_font)
    rfonts.set(qn("w:hAnsi"), en_font)
    rfonts.set(qn("w:cs"), en_font)
    rfonts.set(qn("w:eastAsia"), cn_font)


def init_calc_doc() -> Document:
    """Initialize a standard A4 engineering calculation book (generic university GB layout)."""
    doc = Document()
    section = doc.sections[0]
    section.page_width = Cm(21.0)
    section.page_height = Cm(29.7)
    section.top_margin = Cm(2.5)
    section.bottom_margin = Cm(2.2)
    section.left_margin = Cm(2.6)
    section.right_margin = Cm(2.2)

    normal = doc.styles["Normal"]
    normal.font.name = "Times New Roman"
    normal.font.size = Pt(12)  # 小四
    normal.paragraph_format.line_spacing = Pt(22)  # 固定值 22 磅
    normal.paragraph_format.space_before = Pt(0)
    normal.paragraph_format.space_after = Pt(0)
    rpr = normal.element.get_or_add_rPr()
    rfonts = rpr.get_or_add_rFonts()
    rfonts.set(qn("w:eastAsia"), "宋体")
    return doc


def add_body_text(doc: Document, text: str, *, indent_cm: float = 0.85) -> object:
    p = doc.add_paragraph()
    p.paragraph_format.line_spacing = Pt(22)
    p.paragraph_format.first_line_indent = Cm(indent_cm)
    r = p.add_run(text)
    set_run_fonts(r, cn_font="宋体", en_font="Times New Roman", size_pt=12.0)
    return p


def add_calc_heading(doc: Document, level: int, text: str) -> object:
    """Level 1: 黑体三号加粗(16pt); Level 2: 黑体小三加粗(15pt); Level 3: 黑体四号加粗(14pt)."""
    size_map = {1: 16.0, 2: 15.0, 3: 14.0}
    p = doc.add_paragraph()
    p.paragraph_format.line_spacing = Pt(22)
    p.paragraph_format.space_before = Pt(10 if level == 1 else 6)
    p.paragraph_format.space_after = Pt(6 if level == 1 else 3)
    p.paragraph_format.keep_with_next = True
    r = p.add_run(text)
    set_run_fonts(r, cn_font="黑体", en_font="Times New Roman", size_pt=size_map.get(level, 14.0), bold=True)
    return p


def add_inline_equation(paragraph, latex_expr: str) -> None:
    """Append a native editable inline OMML equation inside an existing paragraph."""
    paragraph._p.append(latex_to_omml(latex_expr))


def _remove_table_borders(table) -> None:
    tbl_pr = table._tbl.tblPr
    borders = OxmlElement("w:tblBorders")
    for edge in ("top", "left", "bottom", "right", "insideH", "insideV"):
        el = OxmlElement(f"w:{edge}")
        el.set(qn("w:val"), "none")
        borders.append(el)
    tbl_pr.append(borders)


def add_numbered_equation(doc: Document, latex_expr: str, eq_number: str = "") -> object:
    """Insert a borderless 3-column layout table with centered OMML equation and right-aligned equation tag."""
    tbl = doc.add_table(rows=1, cols=3)
    tbl.alignment = WD_TABLE_ALIGNMENT.CENTER
    tbl.autofit = False
    _remove_table_borders(tbl)

    widths = [Cm(1.6), Cm(12.6), Cm(2.0)]
    for idx, w in enumerate(widths):
        cell = tbl.cell(0, idx)
        cell.width = w
        cell.vertical_alignment = WD_ALIGN_VERTICAL.CENTER

    p_eq = tbl.cell(0, 1).paragraphs[0]
    p_eq.alignment = WD_ALIGN_PARAGRAPH.CENTER
    p_eq.paragraph_format.space_before = Pt(3)
    p_eq.paragraph_format.space_after = Pt(3)
    omath_para = OxmlElement("m:oMathPara")
    omath_para.append(latex_to_omml(latex_expr))
    p_eq._p.append(omath_para)

    if eq_number:
        p_num = tbl.cell(0, 2).paragraphs[0]
        p_num.alignment = WD_ALIGN_PARAGRAPH.RIGHT
        r = p_num.add_run(f"({eq_number})")
        set_run_fonts(r, cn_font="宋体", en_font="Times New Roman", size_pt=10.5)
    return tbl


def add_caption(doc: Document, text: str, *, is_table: bool = False) -> object:
    """五号宋体 (10.5 pt), centered. Place above tables and below figures."""
    p = doc.add_paragraph()
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    p.paragraph_format.line_spacing = Pt(18)
    p.paragraph_format.space_before = Pt(4 if is_table else 2)
    p.paragraph_format.space_after = Pt(2 if is_table else 6)
    if is_table:
        p.paragraph_format.keep_with_next = True
    r = p.add_run(text)
    set_run_fonts(r, cn_font="宋体", en_font="Times New Roman", size_pt=10.5)
    return p


def add_figure(
    doc: Document,
    image_path: str | Path,
    *,
    width_cm: float = 14.0,
    caption: Optional[str] = None,
) -> object:
    """Insert a centered figure with single line spacing so Normal's fixed 22 pt spacing never clips it."""
    p = doc.add_paragraph()
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    p.paragraph_format.line_spacing = 1.0
    p.paragraph_format.first_line_indent = Cm(0)
    p.paragraph_format.space_before = Pt(4)
    p.paragraph_format.space_after = Pt(2 if caption else 6)
    if caption:
        p.paragraph_format.keep_with_next = True
    p.add_run().add_picture(str(image_path), width=Cm(width_cm))
    if caption:
        add_caption(doc, caption, is_table=False)
    return p

# Backward-compatibility aliases for v3.0 examples & callers
init_usc_doc = init_calc_doc
add_usc_heading = add_calc_heading
