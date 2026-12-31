#!/usr/bin/env python3
"""excel_template_guard.py — Legacy .xlsx template diagnosis, safe cloning/sanitization, and anti-clipping helper.

Designed to prevent common AI failures when processing legacy engineering/cost spreadsheets:
  - Preserves original merged cells, borderless headers, cover underlines, print setup, and white background
  - Never modifies the source workbook in place (always writes to a new output copy)
  - Detects static formula-less exports (formulas=0), broken font names (e.g. '??', empty), color fills,
    and legacy openpyxl fidelity risks (drawings/comments/media/legacy .xls)
  - Monotonic merged-cell-aware row autofit (CJK 2x / ASCII 1x width + explicit newlines + padding, >= original height)
  - Outer border repair for merged cell ranges (prevents missing left/bottom borders)
"""

from __future__ import annotations

import argparse
from collections import Counter
from copy import copy
import json
import math
from pathlib import Path
import re
from typing import Any
import zipfile

import openpyxl
from openpyxl.styles import Border, Font, Side
from openpyxl.utils import get_column_letter

DEFAULT_FONT_WHITELIST = {
    "宋体", "SimSun", "NSimSun", "仿宋", "FangSong", "黑体", "SimHei", "楷体", "KaiTi",
    "微软雅黑", "Microsoft YaHei", "等线", "DengXian",
    "Times New Roman", "Arial", "Calibri", "Cambria", "Consolas", "Courier New",
}

_BROKEN_FONT_RE = re.compile(r"^[\?\s_\-\.\uFFFD]+$")
_DEFAULT_COL_WIDTH = 8.43
_DEFAULT_ROW_HEIGHT = 15.0


def _ensure_xlsx_path(in_path: Path) -> Path:
    p = in_path.resolve()
    if not p.is_file():
        raise FileNotFoundError(f"Workbook not found: {p}")
    ext = p.suffix.lower()
    if ext == ".xls":
        raise ValueError(
            f"Legacy binary .xls file '{p.name}' is not directly supported by openpyxl. "
            "Convert it to .xlsx via Excel/WPS/LibreOffice first, then run excel_template_guard.py on the .xlsx copy."
        )
    if ext not in (".xlsx", ".xlsm"):
        raise ValueError(f"Unsupported workbook extension '{ext}' (expected .xlsx or .xlsm)")
    return p


def _is_broken_font(name: str | None) -> bool:
    if name is None:
        return True
    s = str(name).strip()
    if not s or _BROKEN_FONT_RE.match(s) or "?" in s or "\ufffd" in s:
        return True
    return False


def _inspect_zip_artifacts(xlsx_path: Path) -> dict[str, int]:
    """Detect non-cell OOXML parts (drawings, comments, media, charts) that openpyxl may alter on resave."""
    counts = {"drawings": 0, "comments": 0, "media": 0, "charts": 0}
    try:
        with zipfile.ZipFile(str(xlsx_path), "r") as zf:
            for name in zf.namelist():
                low = name.lower()
                if low.startswith("xl/drawings/") and low.endswith(".xml"):
                    counts["drawings"] += 1
                elif low.startswith("xl/comments") and low.endswith(".xml"):
                    counts["comments"] += 1
                elif low.startswith("xl/media/"):
                    counts["media"] += 1
                elif low.startswith("xl/charts/") and low.endswith(".xml"):
                    counts["charts"] += 1
    except Exception:
        pass
    return counts


def _is_colored_fill(fill: Any) -> str | None:
    if fill is None or not getattr(fill, "fill_type", None) or fill.fill_type == "none":
        return None
    fg = getattr(fill, "fgColor", None)
    if fg is None:
        return None
    rgb = str(getattr(fg, "rgb", "") or "").upper()
    if rgb in ("", "00000000", "FFFFFFFF", "00FFFFFF"):
        if getattr(fg, "type", None) == "theme" and getattr(fg, "theme", None) in (0, None):
            return None
        if getattr(fg, "type", None) == "indexed" and getattr(fg, "indexed", None) in (64, 65, 9, None):
            return None
        if getattr(fg, "type", None) in ("theme", "indexed"):
            return f"{fg.type}:{getattr(fg, fg.type)}"
        return None
    return rgb


def inspect_workbook(
    in_path: Path,
    *,
    whitelist: set[str] | None = None,
) -> dict[str, Any]:
    """Diagnose every sheet: dimensions, merged ranges, formulas=0 static flag, broken fonts, fills, print setup."""
    p = _ensure_xlsx_path(in_path)
    wl = whitelist or DEFAULT_FONT_WHITELIST
    zip_artifacts = _inspect_zip_artifacts(p)

    wb = openpyxl.load_workbook(str(p), data_only=False)
    sheets_report: list[dict[str, Any]] = []
    total_formulas = 0
    total_merged = 0
    global_broken_fonts: Counter[str] = Counter()
    global_non_whitelist_fonts: Counter[str] = Counter()

    for ws in wb.worksheets:
        merged_count = len(ws.merged_cells.ranges)
        total_merged += merged_count
        formula_count = 0
        non_empty_cells = 0
        font_counts: Counter[str] = Counter()
        broken_fonts: Counter[str] = Counter()
        non_wl_fonts: Counter[str] = Counter()
        fill_colors: Counter[str] = Counter()
        fixed_row_heights = 0

        for row_idx, rdim in ws.row_dimensions.items():
            if rdim.height is not None and not rdim.customHeight is False:
                fixed_row_heights += 1

        for row in ws.iter_rows():
            for cell in row:
                val = cell.value
                has_val = val is not None and str(val).strip() != ""
                if has_val:
                    non_empty_cells += 1
                    if isinstance(val, str) and val.startswith("="):
                        formula_count += 1
                if cell.has_style:
                    fname = cell.font.name if cell.font else None
                    if has_val or fname is not None:
                        label = repr(fname) if _is_broken_font(fname) else str(fname)
                        font_counts[label] += 1
                        if _is_broken_font(fname):
                            broken_fonts[label] += 1
                            global_broken_fonts[label] += 1
                        elif str(fname) not in wl:
                            non_wl_fonts[str(fname)] += 1
                            global_non_whitelist_fonts[str(fname)] += 1
                    fcol = _is_colored_fill(cell.fill)
                    if fcol:
                        fill_colors[fcol] += 1

        total_formulas += formula_count
        ps = ws.page_setup
        sheets_report.append({
            "name": ws.title,
            "max_row": ws.max_row,
            "max_col": ws.max_column,
            "non_empty_cells": non_empty_cells,
            "merged_cells_count": merged_count,
            "formula_count": formula_count,
            "is_static_export": formula_count == 0 and non_empty_cells > 0,
            "fixed_row_height_count": fixed_row_heights,
            "broken_fonts": dict(broken_fonts.most_common(10)),
            "non_whitelist_fonts": dict(non_wl_fonts.most_common(10)),
            "top_fonts": dict(font_counts.most_common(8)),
            "colored_fills": dict(fill_colors.most_common(10)),
            "print_setup": {
                "orientation": ps.orientation,
                "paper_size": ps.paperSize,
                "fit_to_width": ps.fitToWidth,
                "fit_to_height": ps.fitToHeight,
                "print_title_rows": ws.print_title_rows,
                "print_title_cols": ws.print_title_cols,
                "print_area": str(ws.print_area) if ws.print_area else "",
            },
        })

    wb.close()

    warnings: list[str] = []
    if total_formulas == 0:
        warnings.append("Workbook has 0 formulas (static legacy export): do NOT rebuild from scratch; edit a sanitized clone in place.")
    if total_merged >= 50:
        warnings.append(f"High merged-cell density ({total_merged} merged ranges): preserve template structure strictly.")
    if global_broken_fonts:
        warnings.append(f"Broken/corrupted font names detected: {dict(global_broken_fonts)} (run sanitize before PDF export).")
    if any(zip_artifacts.values()):
        warnings.append(
            f"Non-cell OOXML parts present ({zip_artifacts}): openpyxl resave may drop or alter legacy drawings/comments; verify output visually."
        )

    return {
        "ok": True,
        "file": str(p),
        "sheet_count": len(sheets_report),
        "total_merged_cells": total_merged,
        "total_formulas": total_formulas,
        "zip_artifacts": zip_artifacts,
        "global_broken_fonts": dict(global_broken_fonts),
        "global_non_whitelist_fonts": dict(global_non_whitelist_fonts),
        "warnings": warnings,
        "sheets": sheets_report,
    }


def _has_cjk(text: str) -> bool:
    return any("\u2e80" <= ch <= "\u9fff" or "\uf900" <= ch <= "\ufaff" for ch in text)


def sanitize_workbook(
    in_path: Path,
    out_path: Path,
    *,
    cjk_font: str = "宋体",
    latin_font: str = "Times New Roman",
    whitelist: set[str] | None = None,
    replace_non_whitelist: bool = False,
) -> dict[str, Any]:
    """Clone workbook to out_path (never mutating source) and normalize broken/non-whitelist font names."""
    src = _ensure_xlsx_path(in_path)
    dst = out_path.resolve()
    if dst == src:
        raise ValueError("Refusing to overwrite original template in place; provide a distinct --out path.")
    dst.parent.mkdir(parents=True, exist_ok=True)
    wl = whitelist or DEFAULT_FONT_WHITELIST

    wb = openpyxl.load_workbook(str(src), data_only=False)
    replaced_cells = 0
    replaced_by_font: Counter[str] = Counter()

    for ws in wb.worksheets:
        for row in ws.iter_rows():
            for cell in row:
                if not cell.has_style or cell.font is None:
                    continue
                fname = cell.font.name
                is_bad = _is_broken_font(fname)
                is_non_wl = (not is_bad) and replace_non_whitelist and (str(fname) not in wl)
                if is_bad or is_non_wl:
                    val_str = "" if cell.value is None else str(cell.value)
                    target_font = cjk_font if (_has_cjk(val_str) or not val_str.strip()) else latin_font
                    new_font = copy(cell.font)
                    new_font.name = target_font
                    cell.font = new_font
                    replaced_cells += 1
                    replaced_by_font[repr(fname)] += 1

    wb.save(str(dst))
    wb.close()
    return {
        "ok": dst.is_file(),
        "input": str(src),
        "output": str(dst),
        "replaced_cells": replaced_cells,
        "replaced_fonts": dict(replaced_by_font),
        "cjk_font": cjk_font,
        "latin_font": latin_font,
    }


def _display_width_units(text: str) -> float:
    """East Asian full-width chars count as 2.0 units, ASCII/half-width as 1.0 unit."""
    total = 0.0
    for ch in text:
        code = ord(ch)
        if code > 127 and ch not in "·×÷±°²³":
            total += 2.0
        else:
            total += 1.0
    return total


def _col_effective_width(ws: Any, col_idx: int) -> float:
    letter = get_column_letter(col_idx)
    cdim = ws.column_dimensions.get(letter)
    if cdim is not None and cdim.width is not None and cdim.width > 0:
        return float(cdim.width)
    return _DEFAULT_COL_WIDTH


def _row_effective_height(ws: Any, row_idx: int) -> float:
    rdim = ws.row_dimensions.get(row_idx)
    if rdim is not None and rdim.height is not None and rdim.height > 0:
        return float(rdim.height)
    return _DEFAULT_ROW_HEIGHT


def autofit_sheet_rows(
    ws: Any,
    *,
    padding_pt: float = 5.0,
    line_height_factor: float = 1.38,
    min_row_height: float | None = None,
    enable_wrap_text: bool = True,
) -> dict[str, Any]:
    """Monotonically expand row heights to eliminate half-clipped text (handles horizontal & vertical merged cells)."""
    merged_top_left: dict[tuple[int, int], tuple[int, int, int, int]] = {}
    merged_non_anchor: set[tuple[int, int]] = set()
    for rng in ws.merged_cells.ranges:
        c1, r1, c2, r2 = rng.bounds
        merged_top_left[(r1, c1)] = (r1, c1, r2, c2)
        for rr in range(r1, r2 + 1):
            for cc in range(c1, c2 + 1):
                if (rr, cc) != (r1, c1):
                    merged_non_anchor.add((rr, cc))

    # Track current heights (never shrink below existing template height)
    target_heights: dict[int, float] = {}
    for r in range(1, ws.max_row + 1):
        base_h = _row_effective_height(ws, r)
        target_heights[r] = max(base_h, float(min_row_height)) if min_row_height else base_h

    vertical_merged_reqs: list[tuple[int, int, float]] = []
    expanded_rows: set[int] = set()

    for r in range(1, ws.max_row + 1):
        for c in range(1, ws.max_column + 1):
            if (r, c) in merged_non_anchor:
                continue
            cell = ws.cell(row=r, column=c)
            val = cell.value
            if val is None:
                continue
            text = str(val)
            if not text.strip():
                continue
            if text.startswith("="):
                continue

            if (r, c) in merged_top_left:
                r1, c1, r2, c2 = merged_top_left[(r, c)]
            else:
                r1, c1, r2, c2 = r, c, r, c

            # Sum column widths across horizontally merged span
            span_col_w = sum(_col_effective_width(ws, cc) for cc in range(c1, c2 + 1))
            font_pt = float(cell.font.size) if (cell.font and cell.font.size) else 10.5
            # Excel width is calibrated for ~11pt Calibri; adjust effective capacity by font size
            eff_chars_per_line = max(2.0, (span_col_w - 0.8) * (10.5 / max(font_pt, 6.0)))

            total_lines = 0
            for raw_ln in text.splitlines() or [""]:
                w_units = _display_width_units(raw_ln)
                wrapped_lines = max(1, math.ceil(w_units / eff_chars_per_line))
                total_lines += wrapped_lines

            if enable_wrap_text and total_lines > 1 and cell.alignment is not None:
                if not cell.alignment.wrap_text:
                    al = copy(cell.alignment)
                    al.wrap_text = True
                    cell.alignment = al

            req_h = total_lines * font_pt * line_height_factor + padding_pt
            if r1 == r2:
                if req_h > target_heights[r1] + 0.1:
                    target_heights[r1] = req_h
                    expanded_rows.add(r1)
            else:
                vertical_merged_reqs.append((r1, r2, req_h))

    # Resolve vertically merged cells by adding any deficit to the last row of the merged span
    for r1, r2, req_h in vertical_merged_reqs:
        cur_span_h = sum(target_heights.get(rr, _DEFAULT_ROW_HEIGHT) for rr in range(r1, r2 + 1))
        if req_h > cur_span_h + 0.1:
            deficit = req_h - cur_span_h
            target_heights[r2] = target_heights.get(r2, _DEFAULT_ROW_HEIGHT) + deficit
            expanded_rows.add(r2)

    for r in expanded_rows:
        ws.row_dimensions[r].height = round(target_heights[r], 2)

    return {
        "sheet": ws.title,
        "expanded_rows_count": len(expanded_rows),
        "sample_expanded": [
            {"row": r, "new_height": round(target_heights[r], 2)}
            for r in sorted(expanded_rows)[:15]
        ],
    }


def autofit_workbook_rows(
    in_path: Path,
    out_path: Path,
    *,
    padding_pt: float = 5.0,
    line_height_factor: float = 1.38,
    sheets: list[str] | None = None,
) -> dict[str, Any]:
    """Run monotonic row autofit across selected or all sheets and save to a new copy."""
    src = _ensure_xlsx_path(in_path)
    dst = out_path.resolve()
    if dst == src:
        raise ValueError("Refusing to overwrite source workbook in place; provide a distinct --out path.")
    dst.parent.mkdir(parents=True, exist_ok=True)

    wb = openpyxl.load_workbook(str(src), data_only=False)
    results = []
    for ws in wb.worksheets:
        if sheets and ws.title not in sheets:
            continue
        results.append(autofit_sheet_rows(ws, padding_pt=padding_pt, line_height_factor=line_height_factor))
    wb.save(str(dst))
    wb.close()
    return {"ok": dst.is_file(), "input": str(src), "output": str(dst), "sheets": results}


def ensure_merged_borders(
    ws: Any,
    *,
    default_style: str = "thin",
    default_color: str = "000000",
    only_if_any_edge_bordered: bool = True,
) -> dict[str, Any]:
    """Repair missing outer border sides on merged ranges (fixes broken left/bottom/right borders)."""
    fixed_ranges = 0
    fixed_cells = 0
    fallback_side = Side(style=default_style, color=default_color)

    for rng in ws.merged_cells.ranges:
        c1, r1, c2, r2 = rng.bounds
        # Collect existing outer edges to decide whether this merged range is part of a bordered grid
        existing_sides: list[Side] = []
        for rr in range(r1, r2 + 1):
            for cc in (c1, c2):
                b = ws.cell(row=rr, column=cc).border
                if b:
                    if cc == c1 and b.left and b.left.style:
                        existing_sides.append(b.left)
                    if cc == c2 and b.right and b.right.style:
                        existing_sides.append(b.right)
        for cc in range(c1, c2 + 1):
            for rr in (r1, r2):
                b = ws.cell(row=rr, column=cc).border
                if b:
                    if rr == r1 and b.top and b.top.style:
                        existing_sides.append(b.top)
                    if rr == r2 and b.bottom and b.bottom.style:
                        existing_sides.append(b.bottom)

        if only_if_any_edge_bordered and not existing_sides:
            # Skip intentionally borderless headers/titles
            continue

        ref_side = copy(existing_sides[0]) if existing_sides else copy(fallback_side)
        range_changed = False
        for rr in range(r1, r2 + 1):
            for cc in range(c1, c2 + 1):
                if rr not in (r1, r2) and cc not in (c1, c2):
                    continue
                cell = ws.cell(row=rr, column=cc)
                cur = cell.border or Border()
                top = cur.top if (cur.top and cur.top.style) else (copy(ref_side) if rr == r1 else cur.top)
                bottom = cur.bottom if (cur.bottom and cur.bottom.style) else (copy(ref_side) if rr == r2 else cur.bottom)
                left = cur.left if (cur.left and cur.left.style) else (copy(ref_side) if cc == c1 else cur.left)
                right = cur.right if (cur.right and cur.right.style) else (copy(ref_side) if cc == c2 else cur.right)
                changed = (
                    (rr == r1 and not (cur.top and cur.top.style))
                    or (rr == r2 and not (cur.bottom and cur.bottom.style))
                    or (cc == c1 and not (cur.left and cur.left.style))
                    or (cc == c2 and not (cur.right and cur.right.style))
                )
                if changed:
                    cell.border = Border(
                        left=left,
                        right=right,
                        top=top,
                        bottom=bottom,
                        diagonal=cur.diagonal,
                        diagonal_direction=cur.diagonal_direction,
                        outline=cur.outline,
                    )
                    fixed_cells += 1
                    range_changed = True
        if range_changed:
            fixed_ranges += 1

    return {"sheet": ws.title, "fixed_ranges": fixed_ranges, "fixed_cells": fixed_cells}


def repair_workbook_borders(
    in_path: Path,
    out_path: Path,
    *,
    default_style: str = "thin",
    only_if_any_edge_bordered: bool = True,
) -> dict[str, Any]:
    """Repair merged-cell outer borders on a clone without adding boxes to borderless headers."""
    src = _ensure_xlsx_path(in_path)
    dst = out_path.resolve()
    if dst == src:
        raise ValueError("Refusing to overwrite source workbook in place; provide a distinct --out path.")
    dst.parent.mkdir(parents=True, exist_ok=True)
    wb = openpyxl.load_workbook(str(src), data_only=False)
    results = [
        ensure_merged_borders(ws, default_style=default_style, only_if_any_edge_bordered=only_if_any_edge_bordered)
        for ws in wb.worksheets
    ]
    wb.save(str(dst))
    wb.close()
    return {"ok": dst.is_file(), "input": str(src), "output": str(dst), "sheets": results}


def main() -> int:
    parser = argparse.ArgumentParser(description="Legacy .xlsx template fidelity guard & anti-clipping helper")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_ins = sub.add_parser("inspect", help="Inspect sheets, merged cells, formulas, fonts, fills, print setup")
    p_ins.add_argument("file")

    p_san = sub.add_parser("sanitize", help="Clone workbook and clean broken/abnormal font names")
    p_san.add_argument("--in", dest="inp", required=True)
    p_san.add_argument("--out", required=True)
    p_san.add_argument("--cjk-font", default="宋体")
    p_san.add_argument("--latin-font", default="Times New Roman")
    p_san.add_argument("--replace-non-whitelist", action="store_true")

    p_af = sub.add_parser("autofit-rows", help="Monotonically expand row heights to prevent clipped text")
    p_af.add_argument("--in", dest="inp", required=True)
    p_af.add_argument("--out", required=True)
    p_af.add_argument("--padding-pt", type=float, default=5.0)
    p_af.add_argument("--line-height-factor", type=float, default=1.38)
    p_af.add_argument("--sheet", action="append", default=None)

    p_mb = sub.add_parser("ensure-merged-borders", help="Repair missing outer borders on bordered merged cells")
    p_mb.add_argument("--in", dest="inp", required=True)
    p_mb.add_argument("--out", required=True)
    p_mb.add_argument("--style", default="thin")
    p_mb.add_argument("--force-all", action="store_true", help="Also box previously borderless merged cells")

    args = parser.parse_args()
    try:
        if args.cmd == "inspect":
            res = inspect_workbook(Path(args.file))
        elif args.cmd == "sanitize":
            res = sanitize_workbook(
                Path(args.inp),
                Path(args.out),
                cjk_font=args.cjk_font,
                latin_font=args.latin_font,
                replace_non_whitelist=args.replace_non_whitelist,
            )
        elif args.cmd == "autofit-rows":
            res = autofit_workbook_rows(
                Path(args.inp),
                Path(args.out),
                padding_pt=args.padding_pt,
                line_height_factor=args.line_height_factor,
                sheets=args.sheet,
            )
        elif args.cmd == "ensure-merged-borders":
            res = repair_workbook_borders(
                Path(args.inp),
                Path(args.out),
                default_style=args.style,
                only_if_any_edge_bordered=not args.force_all,
            )
        else:
            raise ValueError(f"Unknown command: {args.cmd}")
    except Exception as exc:
        print(json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False, indent=2))
        return 1

    print(json.dumps(res, ensure_ascii=False, indent=2))
    return 0 if res.get("ok", False) else 1


if __name__ == "__main__":
    raise SystemExit(main())
