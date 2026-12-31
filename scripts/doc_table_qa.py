#!/usr/bin/env python3
"""doc_table_qa.py — Deterministic PDF table & report QA detector (anti-clipping, font audit, de-AI-hygiene, visual sampling).

Audits rendered PDF reports exported from Excel/Word/WPS/LibreOffice:
  - font_audit      Scans page fonts for fallback/abnormal fonts (e.g. MS-Gothic, '??', unembedded) and U+FFFD / □
  - clip_audit      Cross-checks text span bboxes against PDF clip rects & get_drawings() grid lines to catch
                    half-clipped text ("假乱码"), too-short row heights, and right-border overflows
  - hygiene_audit   Flags draft/provenance words (旧稿/案例模板/暂填/待补/略/若干/TODO/Draft), raw ASCII m2/m3
                    and ≈ symbols, and repetitive remarks columns (>60% identical)
  - structure_audit Flags duplicate table numbers/similar titles (variant sheet leaks), blank pages, and page-number breaks
  - visual_sample   Renders first/last/anomalous/densest pages (+ optional local clip zoom PNGs) and registers them
                    in visual_review_manifest.json for single-image multimodal inspection
"""

from __future__ import annotations

import argparse
from collections import Counter, defaultdict
import json
from pathlib import Path
import re
import sys
from typing import Any

import pymupdf

_HERE = str(Path(__file__).resolve().parent)
if _HERE not in sys.path:
    sys.path.insert(0, _HERE)

DEFAULT_FONT_WHITELIST_PREFIXES = (
    "simsun", "nsimsun", "songti", "stsong", "fangsong", "simhei", "heiti", "kaiti", "stkaiti",
    "microsoftyahei", "msyh", "dengxian", "pingfang", "notosanscjk", "notoserifcjk", "sourcehansans",
    "times", "arial", "calibri", "cambria", "consolas", "courier", "helvetica", "symbol",
)

BAD_FALLBACK_FONTS = (
    "msgothic", "ms-gothic", "mspgothic", "msmincho", "ms-mincho", "mingliu", "pmingliu", "batang", "gulim",
)

_HYGIENE_RULES: list[tuple[str, re.Pattern[str], str]] = [
    ("draft_provenance", re.compile(r"按旧稿计|旧稿|案例模板|暂填|待补|若干"), "正式报表残留草稿或过程溯源词"),
    ("todo_or_draft", re.compile(r"\b(?:TODO|TBD|FIXME)\b|\bDraft\b"), "正式报表残留 TODO/Draft 占位词"),
    ("standalone_omit", re.compile(r"(?:^|[\s:：,，;；(（])(?:略|从略|见略)(?:$|[\s,，;；)）。.])"), "正式报表存在孤立“略/从略”偷懒表述"),
    ("raw_unit_ascii", re.compile(r"(?<![A-Za-z0-9_])m([23])(?![A-Za-z0-9_.])"), "粗糙 ASCII 单位 m2/m3，建议改用上标 m²/m³"),
    ("approx_symbol", re.compile(r"≈"), "工程量/计算式中出现估算符号 ≈，请核实是否为确切值"),
]

_TABLE_NO_RE = re.compile(r"(?:附?表\s*[-－—]?\s*\d+(?:[\.\-－]\d+)*)")
_PAGE_NO_RE = re.compile(r"第\s*(\d+)\s*页\s*[/／]?\s*共\s*(\d+)\s*页")


def _normalize_font_name(raw_name: str) -> str:
    # Strip PDF subset prefix like 'ABCDEF+SimSun'
    s = raw_name.split("+", 1)[-1] if "+" in raw_name else raw_name
    return re.sub(r"[\s_\-]+", "", s).lower()


def font_audit(doc: pymupdf.Document) -> dict[str, Any]:
    """Audit embedded fonts across all pages and scan for U+FFFD / missing-glyph boxes."""
    seen_fonts: dict[str, dict[str, Any]] = {}
    fallback_hits: list[dict[str, Any]] = []
    non_whitelist_hits: list[dict[str, Any]] = []
    glyph_loss_hits: list[dict[str, Any]] = []

    for pno in range(doc.page_count):
        page = doc[pno]
        page_num = pno + 1
        for f in page.get_fonts(full=True):
            # tuple: (xref, ext, ftype, basefont, name, encoding, referencer)
            xref, ext, ftype, basefont = f[0], str(f[1] or ""), str(f[2] or ""), str(f[3] or "")
            norm = _normalize_font_name(basefont)
            if basefont not in seen_fonts:
                seen_fonts[basefont] = {
                    "basefont": basefont,
                    "type": ftype,
                    "ext": ext,
                    "pages": [],
                    "embedded": bool(ext and ext != "n/a"),
                }
            if page_num not in seen_fonts[basefont]["pages"]:
                seen_fonts[basefont]["pages"].append(page_num)

            is_broken = (not basefont.strip()) or ("?" in basefont) or ("\ufffd" in basefont)
            is_bad_fb = any(b in norm for b in BAD_FALLBACK_FONTS)
            is_wl = any(norm.startswith(p) or p in norm for p in DEFAULT_FONT_WHITELIST_PREFIXES)
            if is_broken or is_bad_fb:
                fallback_hits.append({
                    "page": page_num,
                    "basefont": basefont,
                    "type": ftype,
                    "reason": "broken_font_name" if is_broken else "suspicious_fallback_font",
                })
            elif not is_wl:
                non_whitelist_hits.append({
                    "page": page_num,
                    "basefont": basefont,
                    "type": ftype,
                    "embedded": bool(ext and ext != "n/a"),
                })

        txt = page.get_text("text") or ""
        if "\ufffd" in txt or "\u25a1" in txt:
            sample = next((ln.strip()[:60] for ln in txt.splitlines() if "\ufffd" in ln or "\u25a1" in ln), "")
            glyph_loss_hits.append({
                "page": page_num,
                "fffd_count": txt.count("\ufffd"),
                "box_char_count": txt.count("\u25a1"),
                "sample": sample,
            })

    ok = len(fallback_hits) == 0 and len(glyph_loss_hits) == 0
    return {
        "ok": ok,
        "unique_fonts_count": len(seen_fonts),
        "fallback_or_broken_fonts": fallback_hits[:30],
        "non_whitelist_fonts": non_whitelist_hits[:30],
        "glyph_loss_pages": glyph_loss_hits[:30],
        "fonts_summary": list(seen_fonts.values())[:25],
    }


def _extract_grid_segments(page: pymupdf.Page) -> tuple[list[tuple[float, float, float]], list[tuple[float, float, float]], list[pymupdf.Rect]]:
    """Extract horizontal lines (y, x0, x1), vertical lines (x, y0, y1), and active clip rects from page drawings."""
    h_lines: list[tuple[float, float, float]] = []
    v_lines: list[tuple[float, float, float]] = []
    clip_rects: list[fitz.Rect] = []

    for d in page.get_drawings():
        dtype = d.get("type", "")
        if dtype == "clip":
            r = d.get("rect")
            if r is not None and r.width > 1 and r.height > 1:
                clip_rects.append(r)
            continue
        for item in d.get("items", []):
            op = item[0]
            if op == "l":
                p1, p2 = item[1], item[2]
                if abs(p1.y - p2.y) <= 0.8 and abs(p2.x - p1.x) >= 6.0:
                    h_lines.append(((p1.y + p2.y) / 2.0, min(p1.x, p2.x), max(p1.x, p2.x)))
                elif abs(p1.x - p2.x) <= 0.8 and abs(p2.y - p1.y) >= 5.0:
                    v_lines.append(((p1.x + p2.x) / 2.0, min(p1.y, p2.y), max(p1.y, p2.y)))
            elif op == "re":
                r = item[1]
                if r.width >= 6.0 and r.height >= 5.0:
                    h_lines.append((r.y0, r.x0, r.x1))
                    h_lines.append((r.y1, r.x0, r.x1))
                    v_lines.append((r.x0, r.y0, r.y1))
                    v_lines.append((r.x1, r.y0, r.y1))
    return h_lines, v_lines, clip_rects


def clip_audit(
    doc: pymupdf.Document,
    *,
    cjk_bbox_tol_ratio: float = 0.14,
    max_findings: int = 80,
) -> dict[str, Any]:
    """Detect half-clipped text, too-short row heights, border overflows, and PDF clip-rect truncation."""
    findings: list[dict[str, Any]] = []
    anomalous_pages: set[int] = set()

    for pno in range(doc.page_count):
        page = doc[pno]
        page_num = pno + 1
        pw, ph = float(page.rect.width), float(page.rect.height)
        h_lines, v_lines, clip_rects = _extract_grid_segments(page)
        text_dict = page.get_text("dict")

        # Track multi-line stacks within the same vertical table cell
        cell_line_groups: dict[tuple[float, float], list[dict[str, Any]]] = defaultdict(list)

        for blk in text_dict.get("blocks", []):
            if blk.get("type") != 0:
                continue
            for ln in blk.get("lines", []):
                for sp in ln.get("spans", []):
                    txt = str(sp.get("text", "")).strip()
                    if not txt:
                        continue
                    x0, y0, x1, y1 = [float(v) for v in sp["bbox"]]
                    size = max(float(sp.get("size", 9.0)), 4.0)
                    xc = (x0 + x1) / 2.0
                    yc = (y0 + y1) / 2.0
                    tol_y = size * cjk_bbox_tol_ratio
                    tol_x = max(1.2, size * 0.22)

                    # 1. Page edge overflow
                    if x1 > pw - 1.5 or y1 > ph - 1.5 or x0 < -1.0 or y0 < -1.0:
                        findings.append({
                            "page": page_num,
                            "kind": "page_edge_overflow",
                            "text": txt[:40],
                            "bbox": [round(x0, 1), round(y0, 1), round(x1, 1), round(y1, 1)],
                        })
                        anomalous_pages.add(page_num)

                    # 2. Horizontal grid line slicing straight through text interior (classic half-clipped text)
                    top_bound = None
                    bot_bound = None
                    for hy, hx0, hx1 in h_lines:
                        if hx1 < x0 + 1.0 or hx0 > x1 - 1.0:
                            continue
                        overlap_x = min(hx1, x1) - max(hx0, x0)
                        if overlap_x < min(4.0, (x1 - x0) * 0.35):
                            continue
                        if (y0 + tol_y) < hy < (y1 - tol_y):
                            findings.append({
                                "page": page_num,
                                "kind": "horizontal_line_cuts_text",
                                "text": txt[:40],
                                "line_y": round(hy, 1),
                                "font_size": round(size, 1),
                                "bbox": [round(x0, 1), round(y0, 1), round(x1, 1), round(y1, 1)],
                            })
                            anomalous_pages.add(page_num)
                        elif hy <= yc and (top_bound is None or hy > top_bound):
                            top_bound = hy
                        elif hy >= yc and (bot_bound is None or hy < bot_bound):
                            bot_bound = hy

                    # 3. Enclosing cell row height strictly smaller than text font height
                    if top_bound is not None and bot_bound is not None:
                        cell_h = bot_bound - top_bound
                        if 1.0 < cell_h < size * 1.02:
                            findings.append({
                                "page": page_num,
                                "kind": "row_height_smaller_than_font",
                                "text": txt[:40],
                                "cell_height_pt": round(cell_h, 1),
                                "font_size": round(size, 1),
                                "bbox": [round(x0, 1), round(y0, 1), round(x1, 1), round(y1, 1)],
                            })
                            anomalous_pages.add(page_num)
                        elif cell_h <= 120.0:
                            key = (round(top_bound, 1), round(bot_bound, 1))
                            cell_line_groups[key].append({"y0": y0, "y1": y1, "size": size, "text": txt, "bbox": [x0, y0, x1, y1]})

                    # 4. Vertical border line cutting through text interior
                    for vx, vy0, vy1 in v_lines:
                        if vy0 <= yc <= vy1 and (x0 + tol_x) < vx < (x1 - tol_x):
                            findings.append({
                                "page": page_num,
                                "kind": "vertical_border_overflow",
                                "text": txt[:40],
                                "line_x": round(vx, 1),
                                "bbox": [round(x0, 1), round(y0, 1), round(x1, 1), round(y1, 1)],
                            })
                            anomalous_pages.add(page_num)

                    # 5. Active PDF clip rectangle tighter than text span height
                    for cr in clip_rects:
                        if cr.x0 <= xc <= cr.x1 and cr.y0 <= yc <= cr.y1:
                            if (cr.height < size * 1.02) and (y1 - cr.y1 > tol_y or cr.y0 - y0 > tol_y):
                                findings.append({
                                    "page": page_num,
                                    "kind": "pdf_clip_rect_truncation",
                                    "text": txt[:40],
                                    "clip_rect": [round(cr.x0, 1), round(cr.y0, 1), round(cr.x1, 1), round(cr.y1, 1)],
                                    "bbox": [round(x0, 1), round(y0, 1), round(x1, 1), round(y1, 1)],
                                })
                                anomalous_pages.add(page_num)
                                break

                    if len(findings) >= max_findings:
                        break
                if len(findings) >= max_findings:
                    break
            if len(findings) >= max_findings:
                break

        # Check multi-line text stacks inside a tight cell row
        for (tb, bb), spans in cell_line_groups.items():
            if len(findings) >= max_findings:
                break
            if len(spans) < 2:
                continue
            # Group by distinct y baselines (separated by >= 0.65 * font_size)
            spans_sorted = sorted(spans, key=lambda s: s["y0"])
            distinct_lines = [spans_sorted[0]]
            for sp in spans_sorted[1:]:
                if sp["y0"] - distinct_lines[-1]["y0"] >= sp["size"] * 0.65:
                    distinct_lines.append(sp)
            if len(distinct_lines) >= 2:
                avg_sz = sum(s["size"] for s in distinct_lines) / len(distinct_lines)
                cell_h = bb - tb
                min_req_h = len(distinct_lines) * avg_sz * 1.10
                if cell_h < min_req_h:
                    findings.append({
                        "page": page_num,
                        "kind": "multiline_cell_height_deficit",
                        "lines_detected": len(distinct_lines),
                        "cell_height_pt": round(cell_h, 1),
                        "min_required_pt": round(min_req_h, 1),
                        "text": distinct_lines[0]["text"][:40],
                        "bbox": [round(v, 1) for v in distinct_lines[0]["bbox"]],
                    })
                    anomalous_pages.add(page_num)

    return {
        "ok": len(findings) == 0,
        "findings_count": len(findings),
        "anomalous_pages": sorted(anomalous_pages),
        "findings": findings[:max_findings],
    }


def hygiene_audit(doc: pymupdf.Document, *, repeat_threshold: float = 0.60) -> dict[str, Any]:
    """Scan for draft/provenance leaks, raw ASCII m2/m3 & ≈ symbols, and repetitive remarks columns."""
    word_hits: list[dict[str, Any]] = []
    remarks_warnings: list[dict[str, Any]] = []

    for pno in range(doc.page_count):
        page = doc[pno]
        page_num = pno + 1
        pw = float(page.rect.width)
        txt = page.get_text("text") or ""

        for ln in txt.splitlines():
            clean_ln = ln.strip()
            if not clean_ln:
                continue
            for rule, pat, hint in _HYGIENE_RULES:
                m = pat.search(clean_ln)
                if m:
                    word_hits.append({
                        "page": page_num,
                        "rule": rule,
                        "matched": m.group(0),
                        "sample": clean_ln[:55],
                        "hint": hint,
                    })
                    if len(word_hits) >= 80:
                        break
            if len(word_hits) >= 80:
                break

        # Detect repetitive remarks in rightmost column (x0 >= 65% of page width)
        right_col_texts: list[str] = []
        td = page.get_text("dict")
        for blk in td.get("blocks", []):
            if blk.get("type") != 0:
                continue
            for ln in blk.get("lines", []):
                x0 = float(ln["bbox"][0])
                val = "".join(str(sp.get("text", "")) for sp in ln.get("spans", [])).strip()
                if x0 >= pw * 0.65 and len(val) >= 4 and not re.fullmatch(r"[\d\.,\-\+%元万元㎡m²m³]+", val):
                    right_col_texts.append(val)
        if len(right_col_texts) >= 5:
            top_txt, top_cnt = Counter(right_col_texts).most_common(1)[0]
            ratio = top_cnt / len(right_col_texts)
            if ratio > repeat_threshold:
                remarks_warnings.append({
                    "page": page_num,
                    "repeated_text": top_txt[:50],
                    "count": top_cnt,
                    "total_remarks": len(right_col_texts),
                    "ratio": round(ratio, 3),
                    "hint": "右列备注机械复读超过 60%，请核查是否存在模板复制粘贴痕迹",
                })

    ok = len(word_hits) == 0
    return {
        "ok": ok,
        "word_hits_count": len(word_hits),
        "remarks_warnings_count": len(remarks_warnings),
        "word_hits": word_hits[:60],
        "remarks_warnings": remarks_warnings[:20],
    }


def structure_audit(doc: pymupdf.Document) -> dict[str, Any]:
    """Detect duplicate table numbers/titles (variant sheet leaks), blank pages, and page-number sequence breaks."""
    table_no_pages: dict[str, list[dict[str, Any]]] = defaultdict(list)
    blank_pages: list[int] = []
    page_num_issues: list[dict[str, Any]] = []
    prev_page_x: int | None = None
    prev_page_y: int | None = None

    for pno in range(doc.page_count):
        page = doc[pno]
        page_num = pno + 1
        ph = float(page.rect.height)
        raw_txt = page.get_text("text") or ""
        non_ws = re.sub(r"\s+", "", raw_txt)
        if len(non_ws) < 5 and len(page.get_drawings()) < 2 and len(page.get_images()) == 0:
            blank_pages.append(page_num)
            continue

        # Extract header area (top 25% of page) to identify table number + title
        header_lines: list[str] = []
        for blk in page.get_text("dict").get("blocks", []):
            if blk.get("type") != 0:
                continue
            for ln in blk.get("lines", []):
                if float(ln["bbox"][1]) <= ph * 0.25:
                    s = "".join(str(sp.get("text", "")) for sp in ln.get("spans", [])).strip()
                    if s:
                        header_lines.append(s)
        header_blob = " ".join(header_lines)
        m_tbl = _TABLE_NO_RE.search(header_blob)
        m_pg = _PAGE_NO_RE.search(raw_txt)
        if m_tbl:
            tcode = re.sub(r"\s+", "", m_tbl.group(0)).replace("－", "-").replace("—", "-")
            norm_hdr = re.sub(r"第\s*\d+\s*页\s*[/／]?\s*共\s*\d+\s*页", "", header_blob)
            norm_hdr = re.sub(r"\s+", "", norm_hdr)
            px_val = int(m_pg.group(1)) if m_pg else None
            is_explicit_cont = "续表" in header_blob
            prev_list = table_no_pages[tcode]
            is_consecutive_same = (
                bool(prev_list)
                and prev_list[-1]["last_page"] == page_num - 1
                and prev_list[-1]["norm_header"] == norm_hdr
                and (px_val is None or px_val > 1)
            )
            if is_explicit_cont or is_consecutive_same:
                if prev_list:
                    prev_list[-1]["last_page"] = page_num
            else:
                prev_list.append({
                    "page": page_num,
                    "last_page": page_num,
                    "norm_header": norm_hdr,
                    "header_sample": header_blob[:60],
                })

        # Page number sequence check
        if m_pg:
            px, py = int(m_pg.group(1)), int(m_pg.group(2))
            if px > py or px <= 0:
                page_num_issues.append({"page": page_num, "found": m_pg.group(0), "reason": "invalid_page_number_range"})
            elif prev_page_x is not None and prev_page_y == py and px != 1 and px != prev_page_x + 1:
                page_num_issues.append({
                    "page": page_num,
                    "found": m_pg.group(0),
                    "prev_x": prev_page_x,
                    "reason": "page_number_jump_or_break",
                })
            prev_page_x, prev_page_y = px, py
        else:
            prev_page_x, prev_page_y = None, None

    duplicate_tables = [
        {
            "table_no": code,
            "occurrences": [{"page": o["page"], "header_sample": o["header_sample"]} for o in occs],
            "hint": "检测到重复表号起始页，请核实是否误将并存变体表全部导出",
        }
        for code, occs in table_no_pages.items()
        if len(occs) > 1
    ]

    ok = len(duplicate_tables) == 0 and len(blank_pages) == 0 and len(page_num_issues) == 0
    return {
        "ok": ok,
        "page_count": doc.page_count,
        "duplicate_tables": duplicate_tables,
        "blank_pages": blank_pages,
        "page_number_issues": page_num_issues,
    }


def visual_sample(
    pdf_path: Path,
    out_dir: Path,
    *,
    dpi: int = 180,
    max_pages: int = 8,
    crop_anomalies: bool = True,
    manifest_path: Path | None = None,
    audit_data: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Render first, last, densest, and anomalous pages (+ local clip crops) and register visual_review_manifest.json."""
    pdf_path = pdf_path.resolve()
    out_dir = out_dir.resolve()
    out_dir.mkdir(parents=True, exist_ok=True)

    with pymupdf.open(str(pdf_path)) as doc:
        n_pages = doc.page_count
        if n_pages == 0:
            return {"ok": False, "error": "PDF has 0 pages"}

        # Compute densest page by character count
        densities = [(len((doc[i].get_text("text") or "").strip()), i + 1) for i in range(n_pages)]
        densest_page = max(densities, key=lambda pair: pair[0])[1]

        selected: list[tuple[int, str]] = []
        seen_p: set[int] = set()

        def add_page(p: int, reason: str) -> None:
            if 1 <= p <= n_pages and p not in seen_p and len(selected) < max_pages:
                seen_p.add(p)
                selected.append((p, reason))

        add_page(1, "first_page")
        if n_pages > 1:
            add_page(n_pages, "last_page")
        add_page(densest_page, "densest_page")

        clip_findings = []
        if audit_data is not None:
            for p in audit_data.get("clip_audit", {}).get("anomalous_pages", []):
                add_page(int(p), "clip_anomaly")
            for hit in audit_data.get("font_audit", {}).get("fallback_or_broken_fonts", []):
                add_page(int(hit["page"]), "font_anomaly")
            for dup in audit_data.get("structure_audit", {}).get("duplicate_tables", []):
                for occ in dup.get("occurrences", []):
                    add_page(int(occ["page"]), "duplicate_table")
            clip_findings = audit_data.get("clip_audit", {}).get("findings", [])

        rendered: list[dict[str, Any]] = []
        manifest_entries: list[dict[str, Any]] = []
        mat = pymupdf.Matrix(dpi / 72.0, dpi / 72.0)

        for p_num, reason in selected:
            page = doc[p_num - 1]
            out_png = out_dir / f"sample_{pdf_path.stem}_p{p_num:03d}_{reason}.png"
            pix = page.get_pixmap(matrix=mat, alpha=False)
            pix.save(str(out_png))
            rendered.append({"page": p_num, "reason": reason, "output": str(out_png)})
            manifest_entries.append({
                "image": str(out_png),
                "name": f"p{p_num:03d}_{reason}",
                "source": str(pdf_path),
                "region": f"page={p_num} ({reason})",
                "kind": "pdf_table_page",
            })

        # Optional zoomed crops around first 4 detected clip anomalies
        if crop_anomalies and clip_findings:
            zoom_mat = pymupdf.Matrix(max(dpi, 260) / 72.0, max(dpi, 260) / 72.0)
            for idx, cf in enumerate(clip_findings[:4]):
                p_num = int(cf["page"])
                bx = cf.get("bbox")
                if not bx or len(bx) != 4:
                    continue
                page = doc[p_num - 1]
                r = pymupdf.Rect(bx[0] - 40, bx[1] - 25, bx[2] + 40, bx[3] + 25) & page.rect
                if r.width < 10 or r.height < 10:
                    continue
                out_png = out_dir / f"crop_{pdf_path.stem}_p{p_num:03d}_clip_{idx + 1}.png"
                pix = page.get_pixmap(matrix=zoom_mat, clip=r, alpha=False)
                pix.save(str(out_png))
                rendered.append({"page": p_num, "reason": f"clip_zoom_{idx + 1}", "output": str(out_png)})
                manifest_entries.append({
                    "image": str(out_png),
                    "name": f"p{p_num:03d}_clip_zoom_{idx + 1}",
                    "source": str(pdf_path),
                    "region": f"page={p_num} rect={[round(v, 1) for v in (r.x0, r.y0, r.x1, r.y1)]}",
                    "kind": "pdf_clip_crop",
                })

    mf_info: dict[str, Any] = {}
    try:
        import cad_bridge
        mf_path = manifest_path or (out_dir / "visual_review_manifest.json")
        mf_info = cad_bridge.register_visual_review_entries(mf_path, manifest_entries)
    except Exception as exc:
        mf_info = {"manifest_warning": str(exc)}

    return {
        "ok": True,
        "pdf": str(pdf_path),
        "out_dir": str(out_dir),
        "rendered_count": len(rendered),
        "samples": rendered,
        **mf_info,
    }


def run_full_audit(
    pdf_path: Path,
    *,
    sample_dir: Path | None = None,
    dpi: int = 180,
    manifest_path: Path | None = None,
) -> dict[str, Any]:
    """Run all 4 deterministic audits (font, clip, hygiene, structure) + optional visual sampling."""
    p = pdf_path.resolve()
    if not p.is_file():
        raise FileNotFoundError(f"PDF file not found: {p}")

    with pymupdf.open(str(p)) as doc:
        f_res = font_audit(doc)
        c_res = clip_audit(doc)
        h_res = hygiene_audit(doc)
        s_res = structure_audit(doc)

    overall_ok = bool(f_res["ok"] and c_res["ok"] and h_res["ok"] and s_res["ok"])
    report: dict[str, Any] = {
        "ok": overall_ok,
        "file": str(p),
        "summary": {
            "font_ok": f_res["ok"],
            "clip_ok": c_res["ok"],
            "hygiene_ok": h_res["ok"],
            "structure_ok": s_res["ok"],
            "clip_findings": c_res["findings_count"],
            "hygiene_hits": h_res["word_hits_count"],
            "remarks_warnings": h_res["remarks_warnings_count"],
            "duplicate_tables": len(s_res["duplicate_tables"]),
            "blank_pages": len(s_res["blank_pages"]),
        },
        "font_audit": f_res,
        "clip_audit": c_res,
        "hygiene_audit": h_res,
        "structure_audit": s_res,
    }
    if sample_dir is not None:
        report["visual_sample"] = visual_sample(
            p, sample_dir, dpi=dpi, manifest_path=manifest_path, audit_data=report
        )
    return report


def main() -> int:
    parser = argparse.ArgumentParser(description="Deterministic PDF table QA detector & visual sampler")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_all = sub.add_parser("audit", help="Run all 4 audits + optional visual sampling")
    p_all.add_argument("pdf")
    p_all.add_argument("--sample-dir", default=None)
    p_all.add_argument("--dpi", type=int, default=180)
    p_all.add_argument("--manifest", default=None)

    for name in ("font-audit", "clip-audit", "hygiene-audit", "structure-audit"):
        sp = sub.add_parser(name)
        sp.add_argument("pdf")

    p_vs = sub.add_parser("visual-sample", help="Render representative & anomalous PDF pages to PNG + manifest")
    p_vs.add_argument("pdf")
    p_vs.add_argument("--out-dir", required=True)
    p_vs.add_argument("--dpi", type=int, default=180)
    p_vs.add_argument("--max-pages", type=int, default=8)
    p_vs.add_argument("--manifest", default=None)

    args = parser.parse_args()
    try:
        pdf_p = Path(args.pdf).resolve()
        if args.cmd == "audit":
            res = run_full_audit(
                pdf_p,
                sample_dir=Path(args.sample_dir) if args.sample_dir else None,
                dpi=args.dpi,
                manifest_path=Path(args.manifest) if args.manifest else None,
            )
        elif args.cmd == "visual-sample":
            full_for_sample = run_full_audit(pdf_p)
            res = visual_sample(
                pdf_p,
                Path(args.out_dir),
                dpi=args.dpi,
                max_pages=args.max_pages,
                manifest_path=Path(args.manifest) if args.manifest else None,
                audit_data=full_for_sample,
            )
        else:
            with pymupdf.open(str(pdf_p)) as doc:
                if args.cmd == "font-audit":
                    res = font_audit(doc)
                elif args.cmd == "clip-audit":
                    res = clip_audit(doc)
                elif args.cmd == "hygiene-audit":
                    res = hygiene_audit(doc)
                elif args.cmd == "structure-audit":
                    res = structure_audit(doc)
                else:
                    raise ValueError(f"Unknown command: {args.cmd}")
    except Exception as exc:
        print(json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False, indent=2))
        return 1

    print(json.dumps(res, ensure_ascii=False, indent=2))
    return 0 if res.get("ok", False) else 1


if __name__ == "__main__":
    raise SystemExit(main())
