#!/usr/bin/env python3
"""dxf_deep_audit.py — Deep non-invasive DXF audit helpers for AutoCAD Master v4.1.

Provides modular, calibrated checks imported by cad_bridge.py:
  - TTF vs SHX calibrated text bounding box estimator (CJK/fullwidth 1.40x for TTF)
  - Recursive INSERT block expansion (so composite A1 sheets are truly audited)
  - broken_dimension_blocks gate (catches missing/empty *D* geometry blocks)
  - dimension_text_collisions (checks rendered *D* dimension text against lines)
  - text_out_of_frame gate (catches annotations protruding past inner sheet frame)
  - non_windows_fonts audit (flags LiberationMono / OpenSans / DejaVu before AutoCAD)
  - text_hatch_collisions & steel_concrete_penetrations (replaces blind polygonize)
  - expanded engineering_lint (filenames, snake_case, per-prefix plate ordering,
    duplicate legend symbols)
"""
from __future__ import annotations

import math
import re
from typing import Any

from shapely.geometry import LineString, Polygon, box as shapely_box
from shapely.strtree import STRtree

_TTF_CJK_MARKERS = (
    "simsun", "simhei", "msyh", "yahei", "simfang", "fangsong", "simkai", "kaiti",
    "dengxian", "noto", "sourcehan", "pingfang", "songti", "heiti", "arial", "times",
    "calibri", "consolas", ".ttf", ".ttc", ".otf",
)
_NON_WINDOWS_FONT_PATTERNS = (
    "liberation", "opensans", "open sans", "dejavu", "ubuntu", "freefont",
    "freesans", "freemono", "freeserif", "nimbus", "cantarell",
)

_STEEL_LAYER_KEYWORDS = (
    "结构轮廓", "钢构件", "型钢", "角钢", "节点板", "弦杆", "腹杆", "加劲肋",
    "member", "steel", "truss", "gusset", "chord", "web",
)
_CONCRETE_HATCH_KEYWORDS = (
    "混凝土", "柱", "填充", "剖面", "concrete", "column", "hatch", "fill",
)

_FILENAME_LEAK_RE = re.compile(
    r"\b[\w\-]+\.(?:json|py|dxf|dwg|md|csv|yaml|yml|txt|log)\b",
    re.IGNORECASE,
)
_SNAKE_CASE_CODE_RE = re.compile(r"\b[a-zA-Z][a-zA-Z0-9]*_[a-zA-Z0-9_]+\b")
_SNAKE_CASE_WHITELIST = {
    "gb_text", "gb_dim", "a3_l", "a2_l", "a1_l", "a4_p", "q235_b", "q345_b", "q355_b",
    "iso_a3", "iso_a2", "iso_a1", "hp_b300", "hrb_400",
}
_CODE_ASSIGN_RE = re.compile(
    r"\b(?:R_max|M_env|Mr_pos|Mr_neg|w_max|f_max|sigma_max|tau_max)\b|\b(?:hf|lw|tw|tf)\s*=\s*\d",
    re.IGNORECASE,
)
_ITERATION_WORD_RE = re.compile(
    r"(?:拆分升级|由图名.{0,24}拆分|二轮|返工|v[12]\s*整改|旧版综合图|总检修订版|按用户要求|用户接受|已另行归档|旧稿|案例模板|TODO|FIXME|Draft)",
    re.IGNORECASE,
)
_LEGEND_PREFIX_RE = re.compile(r"^\s*([●○◎■□▲△◆◇])")
_PLATE_SPEC_RE = re.compile(
    r"(节点板|底板|加劲肋|盖板|拼接板|垫板|连接板)?\s*(?:[A-Z]{1,4}\d*\s*)?-\s*(\d+(?:\.\d+)?)\s*[×xX*]\s*(\d+(?:\.\d+)?)\s*[×xX*]\s*(\d+(?:\.\d+)?)"
)


def build_style_font_map(doc: Any) -> dict[str, dict[str, Any]]:
    """Return {style_name_lower: {font, ext_family, is_ttf}}."""
    out: dict[str, dict[str, Any]] = {}
    for st in doc.styles:
        fn = str(getattr(st.dxf, "font", "") or "")
        ext = ""
        try:
            ext = str(st.get_extended_font_data()[0] or "")
        except Exception:
            ext = ""
        combined = f"{fn} {ext}".lower()
        is_ttf = any(m in combined for m in _TTF_CJK_MARKERS)
        out[st.dxf.name.lower()] = {
            "name": st.dxf.name,
            "font": fn,
            "ext_family": ext,
            "is_ttf": is_ttf,
        }
    return out


def _char_width_factor(ch: str, is_ttf: bool) -> float:
    code = ord(ch)
    is_wide = code > 127 or (0x2460 <= code <= 0x24FF) or (0x3200 <= code <= 0x33FF)
    if is_ttf:
        if is_wide:
            return 1.40
        if "A" <= ch <= "Z":
            return 0.78
        return 0.66
    else:
        return 1.05 if is_wide else 0.62


def approx_text_box_calibrated(
    entity: Any,
    style_font_map: dict[str, dict[str, Any]] | None = None,
) -> tuple[float, float, float, float] | None:
    """Calibrated axis-aligned bounding box estimator for TEXT/MTEXT/ATTRIB.

    Returns None for empty/whitespace-only text so callers do not count empty strings
    as unsupported text. Uses empirical TTF width factors (SimSun/SimHei CJK 1.40x,
    ASCII upper 0.78x, lower/digit 0.66x) verified against real AutoCAD plots.
    """
    try:
        dt = entity.dxftype()
        st_name = str(entity.dxf.get("style", "Standard") or "Standard").lower()
        is_ttf = bool(style_font_map.get(st_name, {}).get("is_ttf", False)) if style_font_map else False

        def _rotated_aabb(x: float, y: float, x0: float, y0: float, x1: float, y1: float, rot: float) -> tuple[float, float, float, float]:
            if abs(rot % 360.0) < 1e-9:
                return (x + x0, y + y0, x + x1, y + y1)
            rad = math.radians(rot)
            c, s = math.cos(rad), math.sin(rad)
            corners = [(x0, y0), (x1, y0), (x1, y1), (x0, y1)]
            xs = [x + dx * c - dy * s for dx, dy in corners]
            ys = [y + dx * s + dy * c for dx, dy in corners]
            return (min(xs), min(ys), max(xs), max(ys))

        if dt in ("TEXT", "ATTRIB"):
            txt = entity.dxf.text or ""
            if not txt.strip():
                return None
            h = float(entity.dxf.height)
            if h <= 0:
                return None
            ha = int(entity.dxf.get("halign", 0))
            va = int(entity.dxf.get("valign", 0))
            ins = entity.dxf.get("align_point", entity.dxf.insert) if (ha or va) else entity.dxf.insert
            x, y = float(ins.x), float(ins.y)
            rot = float(entity.dxf.get("rotation", 0.0))
            wf = float(entity.dxf.get("width", 1.0) or 1.0)
            w = sum(_char_width_factor(ch, is_ttf) for ch in txt) * h * wf
            if w <= 0:
                return None
            dx0 = -w / 2.0 if ha in (1, 4) else (-w if ha == 2 else 0.0)
            dy0 = -h / 2.0 if (va == 2 or ha == 4) else (-h if va == 3 else 0.0)
            return _rotated_aabb(x, y, dx0, dy0, dx0 + w, dy0 + h, rot)

        if dt == "MTEXT":
            txt = entity.plain_text() or ""
            if not txt.strip():
                return None
            lines = txt.splitlines() or [txt]
            h = float(entity.dxf.char_height)
            if h <= 0:
                return None
            max_line_w = max(sum(_char_width_factor(ch, is_ttf) for ch in ln) for ln in lines) * h
            total_h = max(h, len(lines) * h * 1.45)
            ins = entity.dxf.insert
            x, y = float(ins.x), float(ins.y)
            rot = float(entity.dxf.get("rotation", 0.0))
            ap = int(entity.dxf.get("attachment_point", 1))
            if ap in (1, 4, 7):
                dx0 = 0.0
            elif ap in (2, 5, 8):
                dx0 = -max_line_w / 2.0
            else:
                dx0 = -max_line_w
            if ap in (1, 2, 3):
                dy0 = -total_h
            elif ap in (4, 5, 6):
                dy0 = -total_h / 2.0
            else:
                dy0 = 0.0
            return _rotated_aabb(x, y, dx0, dy0, dx0 + max_line_w, dy0 + total_h, rot)
    except Exception:
        return None
    return None


def iter_expanded_entities(layout: Any, *, max_depth: int = 6) -> list[tuple[Any, str]]:
    """Yield (entity, source_tag) recursively expanding INSERT blocks."""
    results: list[tuple[Any, str]] = []

    def _walk(ent: Any, src: str, depth: int) -> None:
        if ent.dxftype() == "INSERT":
            if depth >= max_depth:
                return
            bname = str(getattr(ent.dxf, "name", "") or "block")
            try:
                for ve in ent.virtual_entities():
                    _walk(ve, f"block:{bname}", depth + 1)
            except Exception:
                pass
            return
        results.append((ent, src))

    for e in layout:
        _walk(e, "modelspace", 0)
    return results


def check_broken_dimension_blocks(doc: Any) -> dict[str, Any]:
    """Detect DIMENSION entities (top-level or inside referenced INSERT blocks) missing *D* geometry.

    When composite sheets copy DIMENSION headers into named blocks without cloning or
    re-rendering their anonymous *D* geometry blocks, AutoCAD renders zero dimensions.
    """
    broken: list[dict[str, Any]] = []
    total_dims = 0
    dim_text_boxes: list[tuple[str, str, tuple[float, float, float, float]]] = []
    style_map = build_style_font_map(doc)

    msp = doc.modelspace()
    # Collect referenced block names from INSERTs in modelspace
    ref_blocks: list[tuple[str, Any]] = []
    seen_blocks: set[str] = set()

    def _inspect_dim(dim_ent: Any, owner: str, tx: float = 0.0, ty: float = 0.0, sx: float = 1.0, sy: float = 1.0) -> None:
        nonlocal total_dims
        total_dims += 1
        gname = str(dim_ent.dxf.get("geometry", "") or "").strip()
        gblk = doc.blocks.get(gname) if gname else None
        g_ents = list(gblk) if gblk is not None else []
        if not gname or gblk is None or len(g_ents) == 0:
            broken.append({
                "owner": owner,
                "handle": str(getattr(dim_ent.dxf, "handle", "")),
                "dimstyle": str(dim_ent.dxf.get("dimstyle", "")),
                "geometry_block": gname,
                "reason": "missing_or_empty_geometry_block",
            })
            return
        # Extract rendered measurement text boxes from *D* block for collision screening
        for ge in g_ents:
            if ge.dxftype() in ("TEXT", "MTEXT"):
                tb = approx_text_box_calibrated(ge, style_map)
                if tb is not None:
                    x0, y0, x1, y1 = tb
                    # Apply parent INSERT scale + offset when inside a block
                    bx0, bx1 = sorted((tx + x0 * sx, tx + x1 * sx))
                    by0, by1 = sorted((ty + y0 * sy, ty + y1 * sy))
                    txt = ge.plain_text() if ge.dxftype() == "MTEXT" else (ge.dxf.text or "")
                    if txt.strip():
                        dim_text_boxes.append((
                            f"dim:{getattr(dim_ent.dxf, 'handle', '')}",
                            txt.strip()[:24],
                            (bx0, by0, bx1, by1),
                        ))

    for e in msp:
        dt = e.dxftype()
        if dt == "DIMENSION":
            _inspect_dim(e, "modelspace")
        elif dt == "INSERT":
            bname = str(getattr(e.dxf, "name", "") or "")
            if bname and bname not in seen_blocks and bname in doc.blocks:
                seen_blocks.add(bname)
                ref_blocks.append((bname, e))
            blk = doc.blocks.get(bname) if bname else None
            if blk is not None:
                ins = e.dxf.insert
                sx = float(e.dxf.get("xscale", 1.0) or 1.0)
                sy = float(e.dxf.get("yscale", 1.0) or 1.0)
                for be in blk:
                    if be.dxftype() == "DIMENSION":
                        _inspect_dim(be, f"block:{bname}", float(ins.x), float(ins.y), sx, sy)

    return {
        "total_dimensions": total_dims,
        "broken_dimension_blocks": broken,
        "dim_text_boxes": dim_text_boxes,
    }


def check_non_windows_fonts(doc: Any) -> list[dict[str, Any]]:
    """Flag text styles referencing Linux/web fonts absent from stock Windows AutoCAD."""
    hits: list[dict[str, Any]] = []
    for st in doc.styles:
        fn = str(getattr(st.dxf, "font", "") or "")
        ext = ""
        try:
            ext = str(st.get_extended_font_data()[0] or "")
        except Exception:
            ext = ""
        combined = f"{fn} {ext}".lower()
        for pat in _NON_WINDOWS_FONT_PATTERNS:
            if pat in combined:
                hits.append({
                    "style": st.dxf.name,
                    "font": fn,
                    "extended_family": ext,
                    "matched": pat,
                    "message": "Non-Windows font may fall back to simplex.shx in AutoCAD; prefer SimSun/simsun.ttc or standard SHX.",
                })
                break
    return hits


def detect_inner_frame_bbox(doc: Any, expanded_entities: list[tuple[Any, str]]) -> tuple[float, float, float, float] | None:
    """Heuristically detect the sheet inner drawing frame bbox (for text_out_of_frame gate)."""
    # Look for large axis-aligned rectangles on frame layers first, then any large closed rectangle
    frame_candidates: list[tuple[float, tuple[float, float, float, float], bool]] = []
    for ent, _ in expanded_entities:
        if ent.dxftype() != "LWPOLYLINE" or not ent.closed:
            continue
        pts = [(float(p[0]), float(p[1])) for p in ent.get_points("xy")]
        if len(pts) < 4:
            continue
        xs = [p[0] for p in pts]
        ys = [p[1] for p in pts]
        x0, x1 = min(xs), max(xs)
        y0, y1 = min(ys), max(ys)
        w, h = x1 - x0, y1 - y0
        if w < 150.0 or h < 120.0:
            continue
        # Must be approximately rectangular (vertices lie near bbox edges)
        if all(min(abs(px - x0), abs(px - x1)) < 1.0 or min(abs(py - y0), abs(py - y1)) < 1.0 for px, py in pts):
            lyr = str(ent.dxf.get("layer", "") or "").lower()
            is_frame_lyr = any(k in lyr for k in ("图框", "border", "frame", "sheet"))
            frame_candidates.append((w * h, (x0, y0, x1, y1), is_frame_lyr))

    if not frame_candidates:
        return None
    # Prefer frame-layer rectangles; if outer & inner border both exist, pick inner frame (2nd largest)
    frame_lyr_rects = [c for c in frame_candidates if c[2]]
    pool = frame_lyr_rects if frame_lyr_rects else frame_candidates
    pool.sort(key=lambda c: c[0], reverse=True)
    if len(pool) >= 2:
        outer_area, outer_bb, _ = pool[0]
        inner_area, inner_bb, _ = pool[1]
        if (
            inner_bb[0] >= outer_bb[0] - 0.5
            and inner_bb[1] >= outer_bb[1] - 0.5
            and inner_bb[2] <= outer_bb[2] + 0.5
            and inner_bb[3] <= outer_bb[3] + 0.5
            and inner_area >= 0.70 * outer_area
        ):
            return inner_bb
    return pool[0][1]


def check_text_out_of_frame(
    text_boxes: list[tuple[str, str, tuple[float, float, float, float]]],
    frame_bbox: tuple[float, float, float, float] | None,
    *,
    tol: float = 0.25,
) -> list[dict[str, Any]]:
    """Flag any TEXT/MTEXT whose calibrated bounding box crosses or protrudes outside the inner frame."""
    if frame_bbox is None or not text_boxes:
        return []
    fx0, fy0, fx1, fy1 = frame_bbox
    hits: list[dict[str, Any]] = []
    for h_txt, txt_val, (x0, y0, x1, y1) in text_boxes:
        # Ignore labels completely far outside the frame (e.g. off-sheet scratch notes)
        if x1 < fx0 - 20.0 or x0 > fx1 + 20.0 or y1 < fy0 - 20.0 or y0 > fy1 + 20.0:
            continue
        edges: list[str] = []
        overflow_mm = 0.0
        if x0 < fx0 - tol:
            edges.append("left")
            overflow_mm = max(overflow_mm, fx0 - x0)
        if x1 > fx1 + tol:
            edges.append("right")
            overflow_mm = max(overflow_mm, x1 - fx1)
        if y0 < fy0 - tol:
            edges.append("bottom")
            overflow_mm = max(overflow_mm, fy0 - y0)
        if y1 > fy1 + tol:
            edges.append("top")
            overflow_mm = max(overflow_mm, y1 - fy1)
        if edges:
            hits.append({
                "text_handle": h_txt,
                "text": txt_val,
                "edges": edges,
                "overflow_mm": round(overflow_mm, 2),
                "text_bbox": [round(x0, 2), round(y0, 2), round(x1, 2), round(y1, 2)],
                "frame_bbox": [round(fx0, 2), round(fy0, 2), round(fx1, 2), round(fy1, 2)],
            })
    return hits


def _extract_hatch_polygons(
    expanded_entities: list[tuple[Any, str]],
    sheet_area: float,
) -> list[tuple[str, str, Polygon]]:
    """Extract valid HATCH outer polygons with area guardrails (10 mm² <= area <= 0.40 * sheet_area)."""
    min_area = 10.0
    max_area = max(sheet_area * 0.40, 2000.0) if sheet_area > 0 else 1e9
    polys: list[tuple[str, str, Polygon]] = []
    for ent, _ in expanded_entities:
        if ent.dxftype() != "HATCH":
            continue
        lyr = str(ent.dxf.get("layer", "0") or "0")
        hdl = str(getattr(ent.dxf, "handle", ""))
        try:
            for path in ent.paths:
                pts: list[tuple[float, float]] = []
                if hasattr(path, "vertices"):
                    pts = [(float(v[0]), float(v[1])) for v in path.vertices]
                elif hasattr(path, "edges"):
                    for edge in path.edges:
                        if hasattr(edge, "start") and hasattr(edge, "end"):
                            pts.append((float(edge.start[0]), float(edge.start[1])))
                            pts.append((float(edge.end[0]), float(edge.end[1])))
                if len(pts) < 3:
                    continue
                poly = Polygon(pts)
                if not poly.is_valid:
                    poly = poly.buffer(0)
                if not poly.is_empty and min_area <= poly.area <= max_area:
                    polys.append((hdl, lyr, poly))
        except Exception:
            continue
    return polys


def check_hatch_and_penetration(
    expanded_entities: list[tuple[Any, str]],
    text_boxes: list[tuple[str, str, tuple[float, float, float, float]]],
    collision_lines: list[tuple[str, str, LineString]],
    sheet_area: float,
) -> dict[str, list[dict[str, Any]]]:
    """Check text-vs-HATCH overlap (>12% area) and steel-vs-concrete HATCH penetration."""
    hatch_polys = _extract_hatch_polygons(expanded_entities, sheet_area)
    text_hatch_collisions: list[dict[str, Any]] = []
    steel_concrete_penetrations: list[dict[str, Any]] = []

    if not hatch_polys:
        return {
            "text_hatch_collisions": text_hatch_collisions,
            "steel_concrete_penetrations": steel_concrete_penetrations,
        }

    h_geoms = [p for _, _, p in hatch_polys]
    h_tree = STRtree(h_geoms)

    # 1. Text vs HATCH
    for h_txt, txt_val, (x0, y0, x1, y1) in text_boxes:
        tbox = shapely_box(x0, y0, x1, y1)
        tarea = max(tbox.area, 1e-6)
        for idx in h_tree.query(tbox, predicate="intersects"):
            hh, hlyr, hpoly = hatch_polys[int(idx)]
            inter = tbox.intersection(hpoly)
            if not inter.is_empty and (inter.area / tarea) > 0.12:
                text_hatch_collisions.append({
                    "text_handle": h_txt,
                    "text": txt_val,
                    "hatch_handle": hh,
                    "hatch_layer": hlyr,
                    "overlap_ratio": round(float(inter.area / tarea), 3),
                })
                if len(text_hatch_collisions) >= 30:
                    break
        if len(text_hatch_collisions) >= 30:
            break

    # 2. Cross-layer steel-vs-concrete HATCH penetration
    concrete_hatches = [
        (hh, hlyr, hpoly)
        for hh, hlyr, hpoly in hatch_polys
        if any(k in hlyr.lower() for k in _CONCRETE_HATCH_KEYWORDS)
    ]
    if concrete_hatches:
        c_geoms = [p.buffer(-0.08) for _, _, p in concrete_hatches]
        valid_c = [(concrete_hatches[i][0], concrete_hatches[i][1], g) for i, g in enumerate(c_geoms) if not g.is_empty]
        if valid_c:
            c_tree = STRtree([g for _, _, g in valid_c])
            for hl, lyr, ln in collision_lines:
                ll = lyr.lower()
                if not any(k in ll for k in _STEEL_LAYER_KEYWORDS):
                    continue
                if any(k in ll for k in ("混凝土", "柱", "concrete", "column")):
                    continue
                for idx in c_tree.query(ln, predicate="intersects"):
                    ch, clyr, cpoly = valid_c[int(idx)]
                    inter = ln.intersection(cpoly)
                    ilen = float(getattr(inter, "length", 0.0))
                    if ilen > 0.30:
                        steel_concrete_penetrations.append({
                            "steel_handle": hl,
                            "steel_layer": lyr,
                            "concrete_hatch_handle": ch,
                            "concrete_layer": clyr,
                            "penetration_len_mm": round(ilen, 3),
                        })
                        if len(steel_concrete_penetrations) >= 25:
                            break
                if len(steel_concrete_penetrations) >= 25:
                    break

    return {
        "text_hatch_collisions": text_hatch_collisions,
        "steel_concrete_penetrations": steel_concrete_penetrations,
    }


def check_duplicate_legend_symbols(
    expanded_entities: list[tuple[Any, str]],
    style_font_map: dict[str, dict[str, Any]],
) -> list[dict[str, Any]]:
    """Detect TEXT starting with ●/○/◎/■ when a geometric circle/polygon sits <= 3.5*h to its left."""
    symbol_centers: list[tuple[float, float, str]] = []
    for ent, _ in expanded_entities:
        dt = ent.dxftype()
        if dt == "CIRCLE":
            r = float(ent.dxf.radius)
            if 0.2 <= r <= 6.0:
                symbol_centers.append((float(ent.dxf.center.x), float(ent.dxf.center.y), str(getattr(ent.dxf, "handle", ""))))
        elif dt == "LWPOLYLINE" and ent.closed:
            pts = [(float(p[0]), float(p[1])) for p in ent.get_points("xy")]
            if len(pts) >= 3:
                xs = [p[0] for p in pts]
                ys = [p[1] for p in pts]
                w, h = max(xs) - min(xs), max(ys) - min(ys)
                if 0.3 <= w <= 8.0 and 0.3 <= h <= 8.0:
                    symbol_centers.append(((min(xs) + max(xs)) / 2.0, (min(ys) + max(ys)) / 2.0, str(getattr(ent.dxf, "handle", ""))))

    if not symbol_centers:
        return []

    hits: list[dict[str, Any]] = []
    for ent, _ in expanded_entities:
        if ent.dxftype() not in ("TEXT", "MTEXT"):
            continue
        txt = ent.plain_text() if ent.dxftype() == "MTEXT" else (ent.dxf.text or "")
        m = _LEGEND_PREFIX_RE.match(txt)
        if not m:
            continue
        tb = approx_text_box_calibrated(ent, style_font_map)
        if tb is None:
            continue
        x0, y0, x1, y1 = tb
        h = max(y1 - y0, 1.0)
        yc = (y0 + y1) / 2.0
        for cx, cy, sh in symbol_centers:
            dx = x0 - cx
            if -0.5 * h <= dx <= 3.5 * h and abs(cy - yc) <= 1.2 * h:
                hits.append({
                    "kind": "duplicate_legend_symbol",
                    "text_handle": str(getattr(ent.dxf, "handle", "")),
                    "symbol_handle": sh,
                    "symbol_char": m.group(1),
                    "text": txt.strip()[:30],
                })
                break
    return hits


def scan_engineering_lint_v41(
    doc: Any,
    expanded_entities: list[tuple[Any, str]],
    style_font_map: dict[str, dict[str, Any]],
) -> list[dict[str, Any]]:
    """Expanded v4.1 engineering lint: filenames, snake_case, iteration words, per-category plate ordering, duplicate legend symbols."""
    findings: list[dict[str, Any]] = []
    # Track plate thickness position per category: {category: set(positions)}
    plate_pos_by_cat: dict[str, dict[str, list[str]]] = {}

    for ent, src in expanded_entities:
        if ent.dxftype() not in ("TEXT", "MTEXT", "ATTRIB"):
            continue
        val = (ent.plain_text() if ent.dxftype() == "MTEXT" else (ent.dxf.text or "")).strip()
        if not val:
            continue
        hdl = str(getattr(ent.dxf, "handle", ""))

        for m in _FILENAME_LEAK_RE.finditer(val):
            findings.append({"kind": "filename_leak", "handle": hdl, "source": src, "match": m.group(0), "sample": val[:40]})
        for m in _CODE_ASSIGN_RE.finditer(val):
            findings.append({"kind": "code_identifier", "handle": hdl, "source": src, "match": m.group(0), "sample": val[:40]})
        for m in _SNAKE_CASE_CODE_RE.finditer(val):
            tok = m.group(0)
            if tok.lower() in _SNAKE_CASE_WHITELIST:
                continue
            if _CODE_ASSIGN_RE.fullmatch(tok):
                continue
            findings.append({"kind": "snake_case_leak", "handle": hdl, "source": src, "match": tok, "sample": val[:40]})
        for m in _ITERATION_WORD_RE.finditer(val):
            findings.append({"kind": "iteration_or_draft_word", "handle": hdl, "source": src, "match": m.group(0), "sample": val[:40]})

        for m in _PLATE_SPEC_RE.finditer(val):
            cat = m.group(1) or "通用钢板"
            nums = [float(m.group(2)), float(m.group(3)), float(m.group(4))]
            min_v = min(nums)
            # Only classify thickness position when one dimension is clearly a plate thickness (<= 40 mm and <= 0.35 * median)
            s_nums = sorted(nums)
            if min_v <= 40.0 and min_v <= 0.45 * s_nums[1]:
                pos_idx = nums.index(min_v)
                pos_label = ("thick_first", "thick_middle", "thick_last")[pos_idx]
                plate_pos_by_cat.setdefault(cat, {}).setdefault(pos_label, []).append(m.group(0))

    # Per-category plate thickness order consistency check (avoids false positives across gusset vs baseplate)
    for cat, pos_map in plate_pos_by_cat.items():
        if len(pos_map) >= 2:
            findings.append({
                "kind": "inconsistent_plate_thickness_order",
                "category": cat,
                "patterns": {k: v[:3] for k, v in pos_map.items()},
                "message": f"{cat} 规格写法中板厚位置前后不统一，请统一为同一种顺序。",
            })

    findings.extend(check_duplicate_legend_symbols(expanded_entities, style_font_map))
    return findings
