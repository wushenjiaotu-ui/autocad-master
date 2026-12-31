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
