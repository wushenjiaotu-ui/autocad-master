#!/usr/bin/env python3
"""cad_layout_helper.py — STRtree-based text-vs-line & text-vs-text collision avoidance helper.

Use during parametric DXF generation so labels (node forces, member marks, dimensions, notes)
automatically step clear of structural bars, arrows, extension lines, and neighboring text boxes.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Any

from shapely.geometry import LineString, box as shapely_box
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
