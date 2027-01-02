#!/usr/bin/env python3
"""cad_layout_helper.py — STRtree-based text-vs-line & text-vs-text collision avoidance helper.

Use during parametric DXF generation so labels (node forces, member marks, dimensions, notes)
automatically step clear of structural bars, arrows, extension lines, and neighboring text boxes.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Any

from shapely.geometry import LineString, MultiLineString, Polygon, box as shapely_box
from shapely.ops import unary_union
from shapely.strtree import STRtree


def estimate_text_size(text: str, height: float, width_factor: float = 1.0) -> tuple[float, float]:
    """Estimate rendered width and height of single- or multi-line DXF TEXT."""
    lines = (text or "").splitlines() or [""]
    w = max(sum(1.0 if ord(ch) > 127 else 0.58 for ch in ln) for ln in lines) * height * width_factor
    h = max(height, len(lines) * height * 1.4)
    return (max(w, height * 0.4), h)


@dataclass
class CollisionAvoidPlacer:
    """Fast shapely STRtree spatial placer for non-overlapping engineering drawing labels."""

    line_obstacles: list[LineString] = field(default_factory=list)
    text_boxes: list[tuple[float, float, float, float]] = field(default_factory=list)
    bounds: tuple[float, float, float, float] | None = None
    _line_tree: STRtree | None = field(default=None, init=False, repr=False)

    def add_line(self, p1: tuple[float, float], p2: tuple[float, float]) -> None:
        if math.hypot(p2[0] - p1[0], p2[1] - p1[1]) > 1e-6:
            self.line_obstacles.append(LineString([p1, p2]))
            self._line_tree = None

    def add_polyline(self, pts: list[tuple[float, float]], closed: bool = False) -> None:
        if len(pts) < 2:
            return
        for i in range(len(pts) - 1):
            self.add_line(pts[i], pts[i + 1])
        if closed and len(pts) > 2:
            self.add_line(pts[-1], pts[0])

    def add_text_obstacle(self, x0: float, y0: float, x1: float, y1: float) -> None:
        self.text_boxes.append((x0, y0, x1, y1))

    def _ensure_tree(self) -> STRtree | None:
        if not self.line_obstacles:
            return None
        if self._line_tree is None:
            self._line_tree = STRtree(self.line_obstacles)
        return self._line_tree

    def score_box(self, bbox: tuple[float, float, float, float], pad: float = 0.25) -> float:
        """Compute penalty score (0.0 means completely collision-free)."""
        x0, y0, x1, y1 = bbox
        penalty = 0.0

        # Out-of-bounds penalty
        if self.bounds is not None:
            bx0, by0, bx1, by1 = self.bounds
            if x0 < bx0 or y0 < by0 or x1 > bx1 or y1 > by1:
                penalty += 1000.0

        # Text-vs-text overlap penalty (heavy)
        px0, py0, px1, py1 = x0 - pad, y0 - pad, x1 + pad, y1 + pad
        for ox0, oy0, ox1, oy1 in self.text_boxes:
            if px0 < ox1 and px1 > ox0 and py0 < oy1 and py1 > oy0:
                ix = min(px1, ox1) - max(px0, ox0)
                iy = min(py1, oy1) - max(py0, oy0)
                penalty += 200.0 + ix * iy * 20.0

        # Text-vs-line intersection penalty (STRtree fast query)
        tree = self._ensure_tree()
        if tree is not None:
            geom = shapely_box(px0, py0, px1, py1)
            for idx in tree.query(geom, predicate="intersects"):
                inter = geom.intersection(self.line_obstacles[int(idx)])
                if not inter.is_empty:
                    penalty += 25.0 + float(getattr(inter, "length", 0.0)) * 5.0

        return penalty

    def place_center(
        self,
        text: str,
        target: tuple[float, float],
        height: float,
        *,
        step_mm: float = 1.6,
        max_rings: int = 5,
        pad: float = 0.3,
        preferred_dirs: list[tuple[float, float]] | None = None,
    ) -> dict[str, Any]:
        """Return best collision-free center (x, y) near target and register its bounding box."""
        w, h = estimate_text_size(text, height)
        tx, ty = target
        dirs = preferred_dirs or [
            (0.0, 0.0),
            (0.0, 1.0), (0.0, -1.0), (1.0, 0.0), (-1.0, 0.0),
            (0.707, 0.707), (-0.707, 0.707), (0.707, -0.707), (-0.707, -0.707),
        ]

        best_xy = (tx, ty)
        best_bbox = (tx - w / 2, ty - h / 2, tx + w / 2, ty + h / 2)
        best_cost = float("inf")

        for ring in range(0, max_rings + 1):
            r = 0.0 if ring == 0 else ring * step_mm
            ring_dirs = [(0.0, 0.0)] if ring == 0 else dirs
            for dx, dy in ring_dirs:
                if ring > 0 and dx == 0.0 and dy == 0.0:
                    continue
                cx, cy = tx + dx * r, ty + dy * r
                bb = (cx - w / 2, cy - h / 2, cx + w / 2, cy + h / 2)
                pen = self.score_box(bb, pad=pad)
                cost = pen + r * 0.15
                if cost < best_cost:
                    best_cost = cost
                    best_xy = (cx, cy)
                    best_bbox = bb
                    if pen == 0.0 and ring == 0:
                        self.text_boxes.append(best_bbox)
                        return {"xy": best_xy, "bbox": best_bbox, "penalty": 0.0, "moved_mm": 0.0}

        self.text_boxes.append(best_bbox)
        moved = math.hypot(best_xy[0] - tx, best_xy[1] - ty)
        return {
            "xy": (round(best_xy[0], 3), round(best_xy[1], 3)),
            "bbox": tuple(round(v, 3) for v in best_bbox),
            "penalty": round(self.score_box(best_bbox, pad=pad) - 200.0 if len(self.text_boxes) > 0 else 0.0, 2),
            "moved_mm": round(moved, 3),
        }


def _iter_linestrings(geom: Any) -> list[LineString]:
    """Flatten shapely LineString / MultiLineString / GeometryCollection into LineStrings."""
    if geom is None or geom.is_empty:
        return []
    gt = geom.geom_type
    if gt == "LineString":
        return [geom] if geom.length > 1e-6 else []
    if gt == "MultiLineString":
        return [g for g in geom.geoms if g.length > 1e-6]
    if gt == "GeometryCollection":
        out: list[LineString] = []
        for g in geom.geoms:
            out.extend(_iter_linestrings(g))
        return out
    return []


def draw_occluded_polygon(
    msp: Any,
    bg_polygon: Polygon | list[tuple[float, float]],
    fg_polygons: list[Polygon | list[tuple[float, float]]],
    *,
    visible_layer: str = "结构轮廓_中",
    hidden_layer: str = "虚线_不可见",
    draw_hidden: bool = False,
    tol: float = 1e-4,
) -> dict[str, Any]:
    """Clip a background polygon's boundary against foreground member polygons.

    - draw_hidden=False (small-scale general elevations): draws only visible segments.
    - draw_hidden=True  (1:5 / 1:10 detail joints): draws visible segments on visible_layer
      and occluded segments on hidden_layer.
    Eliminates double-angle/gusset cross-hatch line clashes and spliced-chord cut-throughs.
    """
    bg_poly = bg_polygon if isinstance(bg_polygon, Polygon) else Polygon(bg_polygon)
    if not bg_poly.is_valid:
        bg_poly = bg_poly.buffer(0)
    boundary = bg_poly.boundary

    valid_fgs: list[Polygon] = []
    for fp in fg_polygons:
        poly = fp if isinstance(fp, Polygon) else Polygon(fp)
        if not poly.is_valid:
            poly = poly.buffer(0)
        if not poly.is_empty:
            valid_fgs.append(poly)

    if not valid_fgs:
        vis_lines = _iter_linestrings(boundary)
        hid_lines: list[LineString] = []
    else:
        fg_union = unary_union(valid_fgs)
        # Tiny shrink prevents boundary-touching lines from falsely turning dashed
        fg_core = fg_union.buffer(-tol) if tol > 0 else fg_union
        if fg_core.is_empty:
            fg_core = fg_union
        vis_lines = _iter_linestrings(boundary.difference(fg_core))
        hid_lines = _iter_linestrings(boundary.intersection(fg_core)) if draw_hidden else []

    vis_count = 0
    hid_count = 0
    for ln in vis_lines:
        coords = list(ln.coords)
        for i in range(len(coords) - 1):
            p1, p2 = coords[i], coords[i + 1]
            if math.hypot(p2[0] - p1[0], p2[1] - p1[1]) > 1e-5:
                msp.add_line(p1, p2, dxfattribs={"layer": visible_layer})
                vis_count += 1

    for ln in hid_lines:
        coords = list(ln.coords)
        for i in range(len(coords) - 1):
            p1, p2 = coords[i], coords[i + 1]
            if math.hypot(p2[0] - p1[0], p2[1] - p1[1]) > 1e-5:
                msp.add_line(p1, p2, dxfattribs={"layer": hidden_layer})
                hid_count += 1

    return {
        "visible_segments": vis_count,
        "hidden_segments": hid_count,
        "visible_length": round(sum(l.length for l in vis_lines), 3),
        "hidden_length": round(sum(l.length for l in hid_lines), 3),
    }


def draw_occluded_segment(
    msp: Any,
    p1: tuple[float, float],
    p2: tuple[float, float],
    fg_polygons: list[Polygon | list[tuple[float, float]]],
    *,
    visible_layer: str = "结构轮廓_粗",
    hidden_layer: str = "虚线_不可见",
    draw_hidden: bool = True,
    tol: float = 1e-4,
) -> dict[str, Any]:
    """Clip a single background line segment (e.g. chord butt-splice seam) against foreground cover/splice angles."""
    seg = LineString([p1, p2])
    valid_fgs: list[Polygon] = []
    for fp in fg_polygons:
        poly = fp if isinstance(fp, Polygon) else Polygon(fp)
        if not poly.is_valid:
            poly = poly.buffer(0)
        if not poly.is_empty:
            valid_fgs.append(poly)
    if not valid_fgs:
        vis_lines = [seg]
        hid_lines: list[LineString] = []
    else:
        fg_union = unary_union(valid_fgs)
        fg_core = fg_union.buffer(-tol) if tol > 0 else fg_union
        if fg_core.is_empty:
            fg_core = fg_union
        vis_lines = _iter_linestrings(seg.difference(fg_core))
        hid_lines = _iter_linestrings(seg.intersection(fg_core)) if draw_hidden else []

    vis_count = 0
    hid_count = 0
    for ln in vis_lines:
        coords = list(ln.coords)
        for i in range(len(coords) - 1):
            msp.add_line(coords[i], coords[i + 1], dxfattribs={"layer": visible_layer})
            vis_count += 1
    for ln in hid_lines:
        coords = list(ln.coords)
        for i in range(len(coords) - 1):
            msp.add_line(coords[i], coords[i + 1], dxfattribs={"layer": hidden_layer})
            hid_count += 1
    return {"visible_segments": vis_count, "hidden_segments": hid_count}


def fit_text_height(
    text: str,
    col_width: float,
    base_h: float,
    *,
    min_h: float = 1.6,
    pad: float = 1.2,
    width_factor: float = 1.0,
) -> dict[str, Any]:
    """Compute a shrunk text height (and wrapped lines if still wider than column) to prevent table border overflow."""
    avail_w = max(col_width - 2.0 * pad, col_width * 0.5, 0.5)
    est_w, _ = estimate_text_size(text, base_h, width_factor=width_factor)
    if est_w <= avail_w:
        return {
            "height": round(base_h, 3),
            "lines": [text],
            "est_width": round(est_w, 3),
            "avail_width": round(avail_w, 3),
            "wrapped": False,
            "fits": True,
        }

    shrunk_h = base_h * (avail_w / max(est_w, 1e-6))
    if shrunk_h >= min_h:
        new_w, _ = estimate_text_size(text, shrunk_h, width_factor=width_factor)
        return {
            "height": round(shrunk_h, 3),
            "lines": [text],
            "est_width": round(new_w, 3),
            "avail_width": round(avail_w, 3),
            "wrapped": False,
            "fits": True,
        }

    # Wrap into multiple lines at min_h when single-line shrink would fall below min_h
    lines: list[str] = []
    cur = ""
    cur_w = 0.0
    for ch in text:
        if ch == "\n":
            lines.append(cur)
            cur, cur_w = "", 0.0
            continue
        cw = (1.0 if ord(ch) > 127 else 0.58) * min_h * width_factor
        if cur and (cur_w + cw) > avail_w:
            lines.append(cur)
            cur, cur_w = ch, cw
        else:
            cur += ch
            cur_w += cw
    if cur or not lines:
        lines.append(cur)
    max_w = max(estimate_text_size(ln, min_h, width_factor=width_factor)[0] for ln in lines)
    return {
        "height": round(min_h, 3),
        "lines": lines,
        "est_width": round(max_w, 3),
        "avail_width": round(avail_w, 3),
        "wrapped": len(lines) > 1,
        "fits": max_w <= avail_w + 1e-3,
    }


def _fit_h(text: str, col_width: float, base_h: float, min_h: float = 1.6, pad: float = 1.2) -> float:
    """Shorthand helper returning fitted height in mm for single-line table cells."""
    return float(fit_text_height(text, col_width, base_h, min_h=min_h, pad=pad)["height"])


def fit_narrow_gap_label(
    text: str,
    clear_gap_mm: float,
    height: float,
    *,
    margin_mm: float = 0.5,
    split_tokens: tuple[str, ...] = (" ", "(", "（", "×", "x", "/"),
) -> dict[str, Any]:
    """Fit a beam/member tag inside a narrow clear gap by auto-splitting into 2 lines when needed."""
    avail = max(clear_gap_mm - 2.0 * margin_mm, 0.2)
    w1, _ = estimate_text_size(text, height)
    if w1 <= avail:
        return {"ok": True, "lines": [text], "est_width": round(w1, 3), "avail_gap": round(avail, 3), "split": False}

    # Try splitting near midpoint on natural delimiters first
    mid = len(text) // 2
    best_pair: tuple[str, str] | None = None
    best_w = float("inf")
    for idx in range(1, len(text)):
        if text[idx] in split_tokens:
            l1 = text[:idx].strip()
            l2 = text[idx:].strip()
            if l1 and l2:
                mw = max(estimate_text_size(l1, height)[0], estimate_text_size(l2, height)[0])
                if mw < best_w:
                    best_w = mw
                    best_pair = (l1, l2)
    if best_pair is None:
        best_pair = (text[:mid], text[mid:])
        best_w = max(estimate_text_size(best_pair[0], height)[0], estimate_text_size(best_pair[1], height)[0])

    return {
        "ok": best_w <= avail,
        "lines": list(best_pair),
        "est_width": round(best_w, 3),
        "avail_gap": round(avail, 3),
        "split": True,
    }


# ===========================================================================
# v4.1 sheet-capacity budget (deterministic, offline, 2D shelf-packing aware).
# Paper sizes follow ISO 216 A-series; default margins follow GB/T 14689
# binding margins (left/right 24 mm, top/bottom 19 mm).
# ===========================================================================
_SHEET_BASE_MM: dict[str, tuple[float, float]] = {
    "A4": (210.0, 297.0),
    "A3": (297.0, 420.0),
    "A2": (420.0, 594.0),
    "A1": (594.0, 841.0),
    "A0": (841.0, 1189.0),
}
_SHEET_ORDER: tuple[str, ...] = ("A4", "A3", "A2", "A1", "A0")
_DEFAULT_MARGINS: dict[str, float] = {"left": 24.0, "right": 24.0, "top": 19.0, "bottom": 19.0}
_STANDARD_SCALE_DENOMINATORS: tuple[float, ...] = (
    1.0, 2.0, 5.0, 10.0, 15.0, 20.0, 25.0, 30.0, 40.0, 50.0, 60.0,
    100.0, 150.0, 200.0, 500.0, 600.0,
)
_OCCUPANCY_TIGHT = 0.65
_OCCUPANCY_SPLIT = 0.78
_MIN_BORDER_MARGIN_MM = 4.0


def _fmt_denominator(denom: float) -> str:
    """Canonical '1:N' display for a scale denominator."""
    if abs(denom - round(denom)) < 1e-9:
        return f"1:{int(round(denom))}"
    return f"1:{round(denom, 4):g}"


def _parse_scale_factor(scale: Any) -> tuple[float, float, str]:
    """Return (factor = drawing_mm/model_mm, denominator, canonical '1:N').

    Accepted forms: denominator number >= 1 (100 -> 1:100), float 0<f<1
    (0.01 -> 1:100), '1:100', '1/100', or a numeric string.
    """
    if scale is None:
        return 1.0, 1.0, "1:1"
    if isinstance(scale, bool):
        raise ValueError("scale must not be a boolean")
    if isinstance(scale, (int, float)):
        val = float(scale)
        if not math.isfinite(val) or val <= 0.0:
            raise ValueError(f"scale must be > 0, got {scale!r}")
        denom = val if val >= 1.0 else 1.0 / val
        return 1.0 / denom, denom, _fmt_denominator(denom)
    if isinstance(scale, str):
        s = scale.strip().replace("：", ":")
        if not s:
            raise ValueError("scale string is empty")
        if ":" in s or "/" in s:
            sep = ":" if ":" in s else "/"
            parts = s.split(sep)
            if len(parts) != 2:
                raise ValueError(f"invalid scale '{scale}' (expected '1:N')")
            try:
                a = float(parts[0].strip())
                b = float(parts[1].strip())
            except ValueError as exc:
                raise ValueError(f"invalid scale '{scale}' (expected '1:N')") from exc
            if not (math.isfinite(a) and math.isfinite(b) and a > 0 and b > 0):
                raise ValueError(f"invalid scale '{scale}' (expected positive '1:N')")
            factor = a / b
            denom = b / a
            return factor, denom, _fmt_denominator(denom)
        try:
            val = float(s)
        except ValueError as exc:
            raise ValueError(f"invalid scale '{scale}' (expected '1:N' or a number)") from exc
        if not math.isfinite(val) or val <= 0.0:
            raise ValueError(f"invalid scale '{scale}'")
        denom = val if val >= 1.0 else 1.0 / val
        return 1.0 / denom, denom, _fmt_denominator(denom)
    raise ValueError(f"unsupported scale type: {type(scale).__name__}")


def _resolve_named_sheet(name: str, margins: dict[str, float]) -> tuple[float, float]:
    import re as _re
    m = _re.fullmatch(r"A([0-4])([PL])", name.upper().strip())
    if not m:
        raise ValueError(f"unknown standard sheet '{name}' (expected A4P..A0L)")
    short, long_side = _SHEET_BASE_MM[f"A{m.group(1)}"]
    return (short, long_side) if m.group(2) == "P" else (long_side, short)


def _clear_size(paper_w: float, paper_h: float, margins: dict[str, float]) -> tuple[float, float]:
    cw = paper_w - margins["left"] - margins["right"]
    ch = paper_h - margins["top"] - margins["bottom"]
    if cw <= 0 or ch <= 0:
        raise ValueError("margins leave no positive clear drawing area")
    return cw, ch


def _pack_shelves_horizontal(
    items: list[tuple[str, float, float]],
    bin_w: float,
    bin_h: float,
    gap: float = 0.0,
) -> list[dict[str, Any]] | None:
    """First-Fit shelf packing along horizontal rows (no view rotation)."""
    tol = 1e-9
    # Each shelf: [y, shelf_h, used_w]
    shelves: list[list[float]] = []
    placed: list[dict[str, Any]] = []
    used_y = 0.0
    for name, w, h in items:
        if w > bin_w + tol or h > bin_h + tol:
            return None
        did_place = False
        for sh in shelves:
            sy, sh_h, used_w = sh
            extra_x = gap if used_w > 0 else 0.0
            if used_w + extra_x + w <= bin_w + tol and h <= sh_h + tol:
                px = used_w + extra_x
                sh[2] = px + w
                placed.append({
                    "name": name,
                    "x": round(px, 3),
                    "y": round(sy, 3),
                    "width": round(w, 3),
                    "height": round(h, 3),
                })
                did_place = True
                break
        if not did_place:
            extra_y = gap if shelves else 0.0
            if used_y + extra_y + h > bin_h + tol:
                return None
            sy = used_y + extra_y
            shelves.append([sy, h, w])
            used_y = sy + h
            placed.append({
                "name": name,
                "x": 0.0,
                "y": round(sy, 3),
                "width": round(w, 3),
                "height": round(h, 3),
            })
    return placed


def _pack_shelves_vertical(
    items: list[tuple[str, float, float]],
    bin_w: float,
    bin_h: float,
    gap: float = 0.0,
) -> list[dict[str, Any]] | None:
    """First-Fit column packing along vertical strips (no view rotation)."""
    swapped = [(name, h, w) for name, w, h in items]
    res = _pack_shelves_horizontal(swapped, bin_h, bin_w, gap=gap)
    if res is None:
        return None
    return [
        {
            "name": p["name"],
            "x": p["y"],
            "y": p["x"],
            "width": p["height"],
            "height": p["width"],
        }
        for p in res
    ]


def _pack_views_2d(
    rects: list[tuple[str, float, float]],
    clear_w: float,
    clear_h: float,
    gap: float = 0.0,
) -> tuple[bool, list[dict[str, Any]]]:
    """Deterministic 2D non-rotating packing check using multiple shelf orderings."""
    if not rects:
        return True, []
    orderings = [
        sorted(rects, key=lambda r: (-r[2], -r[1], r[0])),  # height desc
        sorted(rects, key=lambda r: (-r[1], -r[2], r[0])),  # width desc
        sorted(rects, key=lambda r: (-(r[1] * r[2]), -max(r[1], r[2]), r[0])),  # area desc
    ]
    for ordered in orderings:
        res_h = _pack_shelves_horizontal(ordered, clear_w, clear_h, gap=gap)
        if res_h is not None:
            return True, res_h
        res_v = _pack_shelves_vertical(ordered, clear_w, clear_h, gap=gap)
        if res_v is not None:
            return True, res_v
    return False, []


def _min_standard_sheet_for_size(
    dw: float,
    dh: float,
    margins: dict[str, float],
) -> str | None:
    """Smallest A-series sheet holding drawn size dw x dh."""
    for size in _SHEET_ORDER:
        short, long_side = _SHEET_BASE_MM[size]
        orientations = ("L", "P") if dw >= dh else ("P", "L")
        for orient in orientations:
            pw, ph = (long_side, short) if orient == "L" else (short, long_side)
            cw, ch = _clear_size(pw, ph, margins)
            if dw <= cw + 1e-9 and dh <= ch + 1e-9:
                return f"{size}{orient}"
    return None


def check_row_pitch(
    row_pitch_mm: float,
    bar_h_mm: float,
    text_h_mm: float,
    *,
    min_clearance_mm: float = 3.5,
) -> dict[str, Any]:
    """Verify vertical row pitch between stacked rebar/detail strips (mm)."""
    min_req = float(bar_h_mm) + 2.0 * float(text_h_mm) + float(min_clearance_mm)
    pitch = float(row_pitch_mm)
    deficit = max(0.0, min_req - pitch)
    ok = pitch >= min_req - 1e-9
    return {
        "ok": ok,
        "code": "OK" if ok else "ROW_PITCH_TOO_TIGHT",
        "row_pitch_mm": round(pitch, 3),
        "min_required_mm": round(min_req, 3),
        "deficit_mm": round(deficit, 3),
    }


def check_sheet_capacity(
    sheet_size: str | tuple[float, float] | list[float] | None = None,
    views: list[dict[str, Any]] | None = None,
    margins: dict[str, float] | None = None,
    *,
    sheet: str | tuple[float, float] | list[float] | None = None,
    min_border_margin_mm: float | None = None,
    view_gap_mm: float = 0.0,
) -> dict[str, Any]:
    """Deterministic sheet-capacity budget with 2D shelf-packing feasibility.

    Parameters
    ----------
    sheet_size : 'A4P' | 'A3L' | 'A2L' | 'A1L' | 'A0L' ... or (width_mm, height_mm)
        Named sheets are ISO A-series with L (landscape) / P (portrait) suffix.
        Legacy keyword alias ``sheet=`` is also accepted.
    views : list of {'name': str, 'width': number, 'height': number, 'scale': ...}
        Model-space view sizes in mm; supports optional dual scale ('scale_x',
        'scale_y') and optional annotation padding ('pad_w', 'pad_h' in drawn mm).
    margins : optional override {'left','right','top','bottom'} in mm.
    min_border_margin_mm : optional inner margin check (< 4.0 mm warns BORDER_TOO_TIGHT).
    view_gap_mm : optional minimum drawn gap between adjacent views during 2D packing.
    """
    if sheet_size is None:
        if sheet is None:
            raise ValueError("sheet_size is required (e.g. 'A3L' or (width_mm, height_mm))")
        sheet_size = sheet
    elif sheet is not None:
        raise TypeError("Specify only one of sheet_size or sheet")
    sheet = sheet_size
    if not isinstance(views, (list, tuple)) or not views:
        raise ValueError("views must be a non-empty list")
    m = dict(_DEFAULT_MARGINS)
    if margins:
        if not isinstance(margins, dict):
            raise ValueError("margins must be a dict")
        for k in ("left", "right", "top", "bottom"):
            if k in margins:
                try:
                    m[k] = float(margins[k])
                except (TypeError, ValueError) as exc:
                    raise ValueError(f"margin '{k}' must be numeric") from exc
                if not math.isfinite(m[k]) or m[k] < 0:
                    raise ValueError(f"margin '{k}' must be >= 0")

    warnings: list[dict[str, Any]] = []
    if min_border_margin_mm is not None:
        mb = float(min_border_margin_mm)
        if not math.isfinite(mb) or mb < 0:
            raise ValueError("min_border_margin_mm must be >= 0")
        if mb < _MIN_BORDER_MARGIN_MM - 1e-9:
            warnings.append({
                "code": "BORDER_TOO_TIGHT",
                "min_border_margin_mm": round(mb, 3),
                "recommended_min_mm": _MIN_BORDER_MARGIN_MM,
                "message": f"Inner border clearance {mb:.2f} mm < {_MIN_BORDER_MARGIN_MM:.1f} mm minimum.",
            })
    elif min(m.values()) < _MIN_BORDER_MARGIN_MM - 1e-9:
        warnings.append({
            "code": "BORDER_TOO_TIGHT",
            "min_margin_mm": round(min(m.values()), 3),
            "recommended_min_mm": _MIN_BORDER_MARGIN_MM,
            "message": f"Sheet margin {min(m.values()):.2f} mm < {_MIN_BORDER_MARGIN_MM:.1f} mm minimum.",
        })

    if isinstance(sheet, str):
        sheet_label = sheet.upper().strip()
        if sheet_label in ("A3", "A2", "A1", "A4", "A0"):
            sheet_label += "L"
        paper_w, paper_h = _resolve_named_sheet(sheet_label, m)
    elif isinstance(sheet, (tuple, list)) and len(sheet) == 2:
        try:
            paper_w, paper_h = float(sheet[0]), float(sheet[1])
        except (TypeError, ValueError) as exc:
            raise ValueError("custom sheet dimensions must be numeric") from exc
        if not (math.isfinite(paper_w) and math.isfinite(paper_h) and paper_w > 0 and paper_h > 0):
            raise ValueError("custom sheet dimensions must be > 0")
        sheet_label = f"CUSTOM({paper_w:g}x{paper_h:g})"
    else:
        raise ValueError("sheet must be a standard name like 'A3L' or a (width, height) pair")

    clear_w, clear_h = _clear_size(paper_w, paper_h, m)
    clear_area = clear_w * clear_h
    gap = max(0.0, float(view_gap_mm))

    out_views: list[dict[str, Any]] = []
    pack_rects: list[tuple[str, float, float]] = []
    total_drawn_area = 0.0
    for idx, raw in enumerate(views):
        if not isinstance(raw, dict):
            raise ValueError(f"view #{idx + 1} must be a dict")
        try:
            w = float(raw.get("width"))
            h = float(raw.get("height"))
        except (TypeError, ValueError) as exc:
            raise ValueError(f"view #{idx + 1}: width/height must be numeric") from exc
        if not (math.isfinite(w) and math.isfinite(h) and w > 0 and h > 0):
            raise ValueError(f"view #{idx + 1}: width/height must be > 0")
        vname = str(raw.get("name") or f"view{idx + 1}")
        base_scale = raw.get("scale", 1.0)
        sx_raw = raw.get("scale_x", base_scale)
        sy_raw = raw.get("scale_y", base_scale)
        factor_x, denom_x, scale_x_str = _parse_scale_factor(sx_raw)
        factor_y, denom_y, scale_y_str = _parse_scale_factor(sy_raw)
        pad_w = max(0.0, float(raw.get("pad_w", 0.0) or 0.0))
        pad_h = max(0.0, float(raw.get("pad_h", 0.0) or 0.0))
        dw = w * factor_x + 2.0 * pad_w
        dh = h * factor_y + 2.0 * pad_h
        ov_w = max(0.0, dw - clear_w)
        ov_h = max(0.0, dh - clear_h)
        fits = ov_w <= 1e-9 and ov_h <= 1e-9
        total_drawn_area += dw * dh
        pack_rects.append((vname, dw, dh))

        avail_w_for_geom = max(clear_w - 2.0 * pad_w, 1e-6)
        avail_h_for_geom = max(clear_h - 2.0 * pad_h, 1e-6)
        need_denom = max(1.0, w / avail_w_for_geom, h / avail_h_for_geom)
        feasible = None
        for sd in _STANDARD_SCALE_DENOMINATORS:
            if sd >= need_denom - 1e-9:
                feasible = _fmt_denominator(sd)
                break
        min_sheet = _min_standard_sheet_for_size(dw, dh, m)
        dual_scale = abs(denom_x - denom_y) > 1e-9
        scale_display = f"{scale_x_str} / {scale_y_str}" if dual_scale else scale_x_str
        v_entry: dict[str, Any] = {
            "name": vname,
            "source_mm": {"width": round(w, 4), "height": round(h, 4)},
            "scale": scale_display,
            "scale_denominator": denom_x if not dual_scale else max(denom_x, denom_y),
            "required_scale": scale_display,
            "drawn_mm": {"width": round(dw, 4), "height": round(dh, 4)},
            "fits": fits,
            "overflow_width_mm": round(ov_w, 3),
            "overflow_height_mm": round(ov_h, 3),
            "required_denominator_to_fit": round(need_denom, 4),
            "max_feasible_standard_scale": feasible,
            "min_standard_sheet_for_original_scale": min_sheet,
        }
        if dual_scale:
            v_entry["scale_x"] = scale_x_str
            v_entry["scale_y"] = scale_y_str
        if pad_w > 0 or pad_h > 0:
            v_entry["pad_mm"] = {"pad_w": round(pad_w, 3), "pad_h": round(pad_h, 3)}
        out_views.append(v_entry)

    overflow_views = [v["name"] for v in out_views if not v["fits"]]
    all_fit = not overflow_views
    can_pack_2d, packing_positions = _pack_views_2d(pack_rects, clear_w, clear_h, gap=gap) if all_fit else (False, [])
    packing_status = "OK" if can_pack_2d else "CANNOT_PACK_2D"

    ratio = total_drawn_area / clear_area
    if not all_fit or not can_pack_2d or ratio > _OCCUPANCY_SPLIT:
        verdict = "RECOMMEND_SPLIT_SHEET"
    elif ratio >= _OCCUPANCY_TIGHT:
        verdict = "TIGHT_LAYOUT"
    else:
        verdict = "OK"
    strict_ok = all_fit and can_pack_2d and verdict != "RECOMMEND_SPLIT_SHEET"

    # Smallest standard sheet that fits AND 2D-packs all views at original scales.
    top_min_sheet: str | None = None
    for size in _SHEET_ORDER:
        short, long_side = _SHEET_BASE_MM[size]
        for orient in ("L", "P"):
            pw, ph = (long_side, short) if orient == "L" else (short, long_side)
            cw, ch = _clear_size(pw, ph, m)
            ok_pack, _ = _pack_views_2d(pack_rects, cw, ch, gap=gap)
            if ok_pack:
                top_min_sheet = f"{size}{orient}"
                break
        if top_min_sheet:
            break

    if verdict == "OK":
        recommendation = {"action": "KEEP", "message": f"图幅占用率 {ratio:.1%} 且 2D 装箱可行，可保持当前图幅与比例。"}
    elif verdict == "TIGHT_LAYOUT":
        recommendation = {"action": "TIGHT_LAYOUT_REVIEW", "message": f"图幅占用率 {ratio:.1%} 处于 0.65~0.78 紧张区间，所有视图可 2D 排布，但建议复核标注空间。"}
    else:
        tips: list[str] = []
        for v in out_views:
            if not v["fits"]:
                tip = f"{v['name']} 按 {v['scale']} 超出图幅"
                if v["min_standard_sheet_for_original_scale"]:
                    tip += f"，原比例需改用 {v['min_standard_sheet_for_original_scale']}"
                if v["max_feasible_standard_scale"]:
                    tip += f"，当前图幅最大可用标准比例 {v['max_feasible_standard_scale']}"
                tips.append(tip)
        if all_fit and not can_pack_2d:
            tip = f"虽然总面积占用率仅 {ratio:.1%}，但各视图在二维净空内无法无重叠装箱 (CANNOT_PACK_2D)"
            if top_min_sheet:
                tip += f"，原比例至少需改用 {top_min_sheet} 或拆分图页"
            else:
                tip += "，必须拆分图页"
            tips.append(tip)
        if not tips:
            tips.append(f"图幅占用率 {ratio:.1%} 超过 0.78 阈值，建议拆分视图或加大图幅/减小比例")
        recommendation = {
            "action": "ENLARGE_SHEET_OR_REDUCE_SCALE",
            "message": "；".join(tips) + "。请优先按标准图幅与标准比例反推结果调整，禁止硬压文字或标注。",
        }

    return {
        "ok": True,
        "sheet": sheet_label,
        "paper_mm": {"width": round(paper_w, 3), "height": round(paper_h, 3)},
        "margins_mm": m,
        "clear_mm": {"width": round(clear_w, 3), "height": round(clear_h, 3), "area_mm2": round(clear_area, 2)},
        "views": out_views,
        "view_count": len(out_views),
        "total_drawn_area_mm2": round(total_drawn_area, 2),
        "occupancy_ratio": round(ratio, 6),
        "occupancy_thresholds": {"tight": _OCCUPANCY_TIGHT, "split": _OCCUPANCY_SPLIT},
        "all_views_fit": all_fit,
        "overflow_views": overflow_views,
        "can_pack_2d": can_pack_2d,
        "packing_status": packing_status,
        "packing_positions": packing_positions,
        "min_standard_sheet_for_original_scale": top_min_sheet,
        "verdict": verdict,
        "strict_ok": strict_ok,
        "warnings": warnings,
        "recommendation": recommendation,
        "standard": "ISO 216 图幅 + GB/T 14689 装订边；占用率与 2D 货架装箱双重校核",
    }


# ===========================================================================
# v4.1 dimension geometry protection & safe multi-panel DXF merging.
# Prevents native DIMENSION entities from vanishing in AutoCAD when panels are
# merged into blocks without their anonymous *D* geometry blocks.
# ===========================================================================
def ensure_dimension_geometry(doc: Any) -> dict[str, Any]:
    """Render any DIMENSION in modelspace or user blocks lacking a valid *D* geometry block."""
    checked = 0
    rebuilt = 0
    already_valid = 0
    failed: list[dict[str, Any]] = []

    def _check_layout(layout: Any, scope_name: str) -> None:
        nonlocal checked, rebuilt, already_valid
        for ent in list(layout):
            if ent.dxftype() != "DIMENSION":
                continue
            checked += 1
            geom_name = str(getattr(ent.dxf, "geometry", "") or "").strip()
            valid = False
            if geom_name and geom_name in doc.blocks:
                try:
                    valid = len(doc.blocks.get(geom_name)) > 0
                except Exception:
                    valid = False
            if valid:
                already_valid += 1
                continue
            try:
                ent.render()
                new_geom = str(getattr(ent.dxf, "geometry", "") or "").strip()
                if new_geom and new_geom in doc.blocks and len(doc.blocks.get(new_geom)) > 0:
                    rebuilt += 1
                else:
                    failed.append({"scope": scope_name, "handle": getattr(ent.dxf, "handle", ""), "reason": "empty_after_render"})
            except Exception as exc:
                failed.append({"scope": scope_name, "handle": getattr(ent.dxf, "handle", ""), "reason": str(exc)})

    _check_layout(doc.modelspace(), "MODELSPACE")
    for blk in list(doc.blocks):
        bname = str(blk.name)
        if bname.startswith("*"):
            continue
        _check_layout(blk, bname)

    return {
        "ok": len(failed) == 0,
        "checked": checked,
        "rebuilt": rebuilt,
        "already_valid": already_valid,
        "failed": failed,
    }


def merge_dxf_panels(
    base_doc: Any,
    panel_specs: list[dict[str, Any]],
    *,
    ensure_dims: bool = True,
) -> dict[str, Any]:
    """Import panel DXF files/docs into blocks in base_doc and guarantee *D* dimension geometry.

    Each spec in panel_specs supports:
      - 'path' (str|Path) or 'doc' (ezdxf Drawing)
      - 'block_name' (str, optional; auto-generated if omitted)
      - 'insert' ((x, y), default (0.0, 0.0))
      - 'scale' (float, default 1.0) or 'xscale'/'yscale'
      - 'rotation' (float degrees, default 0.0)
      - 'layer' (str, default '0')
    """
    import ezdxf
    from ezdxf.addons import Importer

    msp = base_doc.modelspace()
    merged: list[dict[str, Any]] = []
    for idx, spec in enumerate(panel_specs):
        src_doc = spec.get("doc")
        if src_doc is None:
            src_path = spec.get("path")
            if not src_path:
                raise ValueError(f"panel #{idx + 1}: must provide 'path' or 'doc'")
            src_doc = ezdxf.readfile(str(src_path))
        bname = str(spec.get("block_name") or f"PANEL_{idx + 1}")
        if bname in base_doc.blocks:
            base_doc.blocks.delete_block(bname, safe=False)
        target_blk = base_doc.blocks.new(name=bname)
        importer = Importer(src_doc, base_doc)
        src_msp = src_doc.modelspace()
        # Import referenced named blocks and styles first, then entities into panel block
        for sblk in src_doc.blocks:
            sname = str(sblk.name)
            if not sname.startswith("*") and sname not in base_doc.blocks:
                try:
                    importer.import_block(sname)
                except Exception:
                    pass
        importer.import_entities(list(src_msp), target_layout=target_blk)
        importer.finalize()

        ins_pt = tuple(spec.get("insert") or (0.0, 0.0))
        scale = float(spec.get("scale", 1.0))
        dxfattribs = {
            "layer": str(spec.get("layer", "0")),
            "xscale": float(spec.get("xscale", scale)),
            "yscale": float(spec.get("yscale", scale)),
            "rotation": float(spec.get("rotation", 0.0)),
        }
        msp.add_blockref(bname, ins_pt, dxfattribs=dxfattribs)
        merged.append({
            "block_name": bname,
            "entity_count": len(target_blk),
            "insert": [round(float(ins_pt[0]), 3), round(float(ins_pt[1]), 3)],
        })

    dim_report = ensure_dimension_geometry(base_doc) if ensure_dims else None
    return {
        "ok": True if dim_report is None else bool(dim_report["ok"]),
        "merged_panels": merged,
        "dimension_geometry": dim_report,
    }
