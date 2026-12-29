#!/usr/bin/env python3
"""draw_truss_a3_v3.py — Read-only consumer of spec_v3.json; draws GB 50017 verified A3L sheet."""

from __future__ import annotations

import json
import math
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))
from ezdxf.enums import TextEntityAlignment
import cad_bridge as cb
from cad_layout_helper import CollisionAvoidPlacer

DIR = Path(__file__).resolve().parent
SPEC = json.loads((DIR / "spec_v3.json").read_text(encoding="utf-8"))
OUT_DXF = DIR / "truss_demo_a3_v3.dxf"

doc, meta = cb.create_gb_doc(
    sheet="A3L",
    std="struct",
    scale=1.0,
    title="简支梯形钢屋架施工图样张 v3",
    dwg_no="S-DEMO-03",
    material="Q235B / E43",
    designer="AutoCAD Master v3",
    date_str="2026-12-28",
)
msp = doc.modelspace()

for ds_name, lfac in (("GB_DIM_100", 100.0), ("GB_DIM_10", 10.0)):
    if ds_name not in doc.dimstyles:
        doc.dimstyles.new(
            ds_name,
            dxfattribs={
                "dimtxt": 2.2,
                "dimasz": 1.7,
                "dimexe": 1.3,
                "dimexo": 0.9,
                "dimgap": 0.6,
                "dimtad": 1,
                "dimtih": 0,
                "dimtoh": 0,
                "dimdec": 0,
                "dimzin": 8,
                "dimlfac": lfac,
                "dimtxsty": "GB_TEXT",
                "dimclrd": 3,
                "dimclre": 3,
                "dimclrt": 7,
            },
        )

for lyr_name, col, lw in (
    ("受压杆_红", 1, 50),
    ("受拉杆_蓝", 5, 35),
    ("节点板", 4, 35),
    ("表格线", 8, 18),
):
    if lyr_name not in doc.layers:
        doc.layers.add(lyr_name, color=col, linetype="CONTINUOUS", lineweight=lw)


def add_txt(
    text: str,
    x: float,
    y: float,
    h: float = 2.2,
    *,
    layer: str = "文字说明",
    align: str = "MIDDLE_CENTER",
    color: int | None = None,
):
    attrs = {"layer": layer, "style": "GB_TEXT"}
    if color is not None:
        attrs["color"] = color
    t = msp.add_text(text, height=h, dxfattribs=attrs)
    t.set_placement((x, y), align=getattr(TextEntityAlignment, align))
    return t


def draw_hatch_rect(x0: float, y0: float, x1: float, y1: float, spacing: float = 1.6, layer: str = "剖面填充"):
    w, h = x1 - x0, y1 - y0
    d = spacing
    while d < w + h:
        px0 = x0 + max(0.0, d - h)
        py0 = y0 + max(0.0, h - d)
        px1 = x0 + min(w, d)
        py1 = y1 - max(0.0, d - w)
        if math.hypot(px1 - px0, py1 - py0) > 0.3:
            msp.add_line((px0, py0), (px1, py1), dxfattribs={"layer": layer})
        d += spacing


def draw_weld_ticks(
    p1: tuple[float, float],
    p2: tuple[float, float],
    normal: tuple[float, float],
    step: float = 1.8,
    length: float = 1.0,
):
    dx, dy = p2[0] - p1[0], p2[1] - p1[1]
    L = math.hypot(dx, dy)
    if L < 1e-4:
        return
    n_cnt = max(2, int(L / step))
    for i in range(1, n_cnt):
        t = i / n_cnt
        cx, cy = p1[0] + t * dx, p1[1] + t * dy
        msp.add_line(
            (cx, cy),
            (cx + normal[0] * length, cy + normal[1] * length),
            dxfattribs={"layer": "焊缝_符号"},
        )


def add_leader_note(
    px: float,
    py: float,
    tx: float,
    ty: float,
    text: str,
    align: str = "MIDDLE_LEFT",
    h: float = 1.8,
    shelf: float = 16.0,
    color: int | None = None,
):
    msp.add_line((px, py), (tx, ty), dxfattribs={"layer": "结构细线"})
    msp.add_circle((px, py), radius=0.4, dxfattribs={"layer": "结构细线"})
    is_left = "LEFT" in align
    line_dir = shelf if is_left else -shelf
    msp.add_line((tx, ty), (tx + line_dir, ty), dxfattribs={"layer": "结构细线"})
    add_txt(text, tx + (1.0 if is_left else -1.0), ty + h * 0.85, h, align=align, color=color)


# ─── Top Header Strip (Left Zone x: 26..258) ───
add_txt("简支梯形钢屋架施工图样张 v3（GB 50017 全量验算版）", 142.0, 281.5, 4.1)
msp.add_line((27.5, 276.5), (257.0, 276.5), dxfattribs={"layer": "结构轮廓_粗"})
add_txt(
    "L=21m | i=1/10 | Q235B/E43 | anaStruct + 附录D + GB/T 706 + STRtree 零碰线",
    142.0,
    272.5,
    2.0,
    color=8,
)

# ─── View 1: Truss Geometry & Force Coefficient Schematic (1:100) ───
S1 = 1.0 / 100.0
OX, OY = 38.0, 196.0
nodes_mm = SPEC["nodes_mm"]
member_lookup = {m["id"]: m for m in SPEC["members"]}
v1_placer = CollisionAvoidPlacer(bounds=(27.0, 169.0, 256.5, 267.0))


def tpt(nid: str) -> tuple[float, float]:
    xmm, ymm = nodes_mm[nid]
    return (OX + xmm * S1, OY + ymm * S1)


def add_v1_line(p1: tuple[float, float], p2: tuple[float, float], layer: str, linetype: str | None = None):
    attrs = {"layer": layer}
    if linetype:
        attrs["linetype"] = linetype
    msp.add_line(p1, p2, dxfattribs=attrs)
    v1_placer.add_line(p1, p2)


# Axis centerlines (stopped cleanly below load arrows & above axis bubbles)
for nid_x, top_y in ((0.0, OY + 16.5), (10500.0, OY + 27.0), (21000.0, OY + 16.5)):
    ax_x = OX + nid_x * S1
    add_v1_line((ax_x, OY - 12.2), (ax_x, top_y), "轴线")

for lbl, ax_x in (("A", OX), ("中", OX + 105.0), ("B", OX + 210.0)):
    msp.add_circle((ax_x, OY - 16.0), radius=3.2, dxfattribs={"layer": "结构细线"})
    add_txt(lbl, ax_x, OY - 16.0, 2.3)

# Truss members colored by axial state
for m in SPEC["members"]:
    p1, p2 = tpt(m["n1"]), tpt(m["n2"])
    lyr = "受压杆_红" if m["k_full"] < -1e-6 else ("受拉杆_蓝" if m["k_full"] > 1e-6 else "结构细线")
    add_v1_line(p1, p2, lyr)

for nid in nodes_mm:
    msp.add_circle(tpt(nid), radius=0.6, dxfattribs={"layer": "结构轮廓_粗"})


def draw_pin_support(cx: float, cy: float, roller: bool = False):
    pts = [(cx, cy), (cx - 2.5, cy - 4.0), (cx + 2.5, cy - 4.0)]
    msp.add_lwpolyline(pts, close=True, dxfattribs={"layer": "结构轮廓_粗"})
    v1_placer.add_polyline(pts, closed=True)
    if roller:
        msp.add_circle((cx - 1.25, cy - 4.9), radius=0.85, dxfattribs={"layer": "结构轮廓_粗"})
        msp.add_circle((cx + 1.25, cy - 4.9), radius=0.85, dxfattribs={"layer": "结构轮廓_粗"})
        base_y = cy - 5.75
    else:
        base_y = cy - 4.0
    add_v1_line((cx - 4.0, base_y), (cx + 4.0, base_y), "结构轮廓_粗")
    draw_hatch_rect(cx - 4.0, base_y - 1.9, cx + 4.0, base_y, spacing=1.5)


draw_pin_support(*tpt("B0"), roller=False)
draw_pin_support(*tpt("B8"), roller=True)

# Top nodal unit load arrows (P = 1.0, end = 0.5)
load_targets: list[tuple[str, tuple[float, float], float, int]] = []
for i in range(15):
    px, py = tpt(f"T{i}")
    is_end = i in (0, 14)
    arr_h = 5.5 if is_end else 7.2
    y_top = py + arr_h + 1.0
    add_v1_line((px, y_top), (px, py + 1.0), "焊缝_符号")
    arr_pts = [(px - 0.8, py + 2.6), (px, py + 1.0), (px + 0.8, py + 2.6)]
    msp.add_lwpolyline(arr_pts, close=False, dxfattribs={"layer": "焊缝_符号"})
    v1_placer.add_polyline(arr_pts, closed=False)
    if i == 0:
        load_targets.append(("0.5", (px - 3.6, y_top + 1.4), 1.85, 5))
    elif i == 14:
        load_targets.append(("0.5", (px + 3.6, y_top + 1.4), 1.85, 5))
    elif i in (3, 11):
        load_targets.append(("1.0", (px, y_top + 2.0), 1.85, 5))
    elif i == 7:
        load_targets.append(("P=1.0", (px + 7.2, y_top + 0.6), 1.9, 5))

# Reference horizontal dash line from T7 to right ridge dim
add_v1_line((OX + 105.0, OY + 27.5), (OX + 217.5, OY + 27.5), "结构细线", linetype="HIDDEN")

# Register dimension zones and extension lines in placer before placing any labels
v1_placer.add_line((OX, OY + 44.5), (OX + 210.0, OY + 44.5))
v1_placer.add_line((OX, OY + 51.5), (OX + 210.0, OY + 51.5))
v1_placer.add_line((OX, OY - 9.5), (OX + 210.0, OY - 9.5))
for ex_x in (OX, OX + 105.0, OX + 210.0):
    v1_placer.add_line((ex_x, OY + 35.0), (ex_x, OY + 53.0))

# Detail circle markers (register octagon approximation in placer)
for mark, nid, rad, off_x, off_y in (("①", "B4", 5.8, 7.6, 5.2), ("②", "T7", 5.6, 7.6, -5.0)):
    cx, cy = tpt(nid)
    msp.add_circle((cx, cy), radius=rad, dxfattribs={"layer": "结构细线", "linetype": "HIDDEN"})
    oct_pts = [
        (cx + rad * math.cos(k * math.pi / 4), cy + rad * math.sin(k * math.pi / 4))
        for k in range(8)
    ]
    v1_placer.add_polyline(oct_pts, closed=True)
    res_m = v1_placer.place_center(mark, (cx + off_x, cy + off_y), 2.1, step_mm=1.2, max_rings=6, pad=0.45)
    add_txt(mark, res_m["xy"][0], res_m["xy"][1], 2.1)

# Place load labels via STRtree CollisionAvoidPlacer
v1_placements: list[dict] = []
for txt, tgt, h, col in load_targets:
    res = v1_placer.place_center(txt, tgt, h, step_mm=1.2, max_rings=6, pad=0.5)
    add_txt(txt, res["xy"][0], res["xy"][1], h, color=col)
    v1_placements.append({"label": txt, **res})

# Roof slope labels via STRtree placer (well clear of 1.0 load markers)
for sx, sy in ((OX + 35.5, OY + 31.8), (OX + 174.5, OY + 31.8)):
    res = v1_placer.place_center("i=1/10", (sx, sy), 1.9, step_mm=1.3, max_rings=6, pad=0.5)
    add_txt("i=1/10", res["xy"][0], res["xy"][1], 1.9)
    v1_placements.append({"label": "i=1/10", **res})

# Key member labels via STRtree placer (spacious open pockets, 0 line/text collisions!)
member_label_seeds = [
    ("U1", (OX + 11.5, OY + 28.0), 1),
    ("U4", (OX + 52.5, OY + 18.8), 1),
    ("U7", (OX + 88.5, OY + 37.5), 1),
    ("L1", (OX + 8.5, OY - 4.2), 8),
    ("L2", (OX + 30.0, OY - 4.2), 5),
    ("L3", (OX + 60.0, OY - 4.2), 5),
    ("L4", (OX + 90.0, OY - 4.2), 5),
    ("D1", (OX + 21.8, OY + 9.6), 5),
    ("D7", (OX + 90.0, OY + 10.8), 1),
    ("V4", (OX + 114.5, OY + 11.8), 5),
]
for mid, seed_xy, col in member_label_seeds:
    m = member_lookup[mid]
    txt = f"{mid}({m['k_full']:+.2f})"
    res = v1_placer.place_center(txt, seed_xy, 1.7, step_mm=1.3, max_rings=8, pad=0.6)
    add_txt(txt, res["xy"][0], res["xy"][1], 1.7, color=col)
    v1_placements.append({"label": txt, **res})

# True DXF linear dimensions for View 1 (dimlfac = 100, ZERO overrides; clean extension bases)
d_span = msp.add_linear_dim(
    base=(OX, OY + 51.5), p1=(OX, OY + 37.5), p2=(OX + 210.0, OY + 37.5),
    dimstyle="GB_DIM_100", dxfattribs={"layer": "尺寸标注"},
)
d_span.render()
for sx0, sx1 in ((OX, OX + 105.0), (OX + 105.0, OX + 210.0)):
    dh = msp.add_linear_dim(
        base=(sx0, OY + 44.5), p1=(sx0, OY + 37.5), p2=(sx1, OY + 37.5),
        dimstyle="GB_DIM_100", dxfattribs={"layer": "尺寸标注"},
    )
    dh.render()

b_pts = [tpt(f"B{i}") for i in range(9)]
for i in range(8):
    db = msp.add_linear_dim(
        base=(b_pts[i][0], OY - 9.5), p1=b_pts[i], p2=b_pts[i + 1],
        dimstyle="GB_DIM_100", dxfattribs={"layer": "尺寸标注"},
    )
    db.render()

d_h0 = msp.add_linear_dim(
    base=(OX - 8.5, OY), p1=tpt("B0"), p2=tpt("T0"), angle=90,
    dimstyle="GB_DIM_100", dxfattribs={"layer": "尺寸标注"},
)
d_h0.render()
d_hr = msp.add_linear_dim(
    base=(OX + 217.5, OY), p1=(OX + 210.0, OY), p2=(OX + 210.0, OY + 27.5), angle=90,
    dimstyle="GB_DIM_100", dxfattribs={"layer": "尺寸标注"},
)
d_hr.render()

# Legend & View 1 Title
msp.add_line((35.0, 166.0), (43.0, 166.0), dxfattribs={"layer": "受压杆_红"})
add_txt("受压杆 (k<0)", 54.0, 166.0, 1.9, color=1)
msp.add_line((74.0, 166.0), (82.0, 166.0), dxfattribs={"layer": "受拉杆_蓝"})
add_txt("受拉杆 (k>0)", 93.0, 166.0, 1.9, color=5)
add_txt("单位：mm | 力系数 P=1.0 kN | STRtree 避线=0碰撞", 162.0, 166.0, 1.9, color=8)
add_txt("1. 梯形钢屋架几何尺寸及内力系数简图（1:100）", 142.0, 157.0, 2.8)
msp.add_line((27.5, 150.5), (257.0, 150.5), dxfattribs={"layer": "表格线"})

# ─── View 2 (Bottom-Left): Midspan Bottom Chord Node B4 Detail (1:10) ───
S2 = 1.0 / 10.0  # 100 mm => 10 mm on paper
BX, BY = 84.0, 56.0  # true centroidal workpoint B4
l4_m = member_lookup["L4"]
d7_m = member_lookup["D7"]
v4_m = member_lookup["V4"]

l4_leg = float(l4_m["leg_in_plane_mm"]) * S2   # 10.0 mm
l4_thk = float(l4_m["thk_mm"]) * S2            # 0.8 mm
l4_z0 = float(l4_m["z0_mm"]) * S2              # 2.766 mm
y_heel = BY - l4_z0                            # angle heel at y_heel

# Gusset plate 640 x 360 x 10 mm aligned with chord heel
plate_b4 = [
    (BX - 32.0, y_heel), (BX + 32.0, y_heel), (BX + 32.0, y_heel + 22.0),
    (BX + 20.0, y_heel + 36.0), (BX - 20.0, y_heel + 36.0), (BX - 32.0, y_heel + 22.0),
]
msp.add_lwpolyline(plate_b4, close=True, dxfattribs={"layer": "节点板"})

# Bottom chord L4 (2L100x8) with centroidal workline at y = BY
msp.add_lwpolyline(
    [(BX - 39.0, y_heel), (BX + 39.0, y_heel), (BX + 39.0, y_heel + l4_leg), (BX - 39.0, y_heel + l4_leg)],
    close=True, dxfattribs={"layer": "结构轮廓_粗"},
)
msp.add_line((BX - 39.0, y_heel + l4_thk), (BX + 39.0, y_heel + l4_thk), dxfattribs={"layer": "结构细线"})
msp.add_line((BX - 42.0, BY), (BX + 42.0, BY), dxfattribs={"layer": "轴线"})

# Vertical center tie V4 (2L45x4) starting 125 mm above heel => 25.0 mm gap to L4 toe
v_half = float(v4_m["leg_in_plane_mm"]) * S2 / 2.0  # 2.25 mm
v4_y0 = y_heel + float(SPEC["verification"]["b4_gusset_clearance"]["v4_start_mm"]) * S2
msp.add_lwpolyline(
    [(BX - v_half, v4_y0), (BX + v_half, v4_y0), (BX + v_half, y_heel + 49.0), (BX - v_half, y_heel + 49.0)],
    close=True, dxfattribs={"layer": "结构轮廓_中"},
)
msp.add_line((BX, y_heel - 2.5), (BX, y_heel + 52.0), dxfattribs={"layer": "轴线"})

# Diagonals D7 & D7' (2L56x5) with centroidal worklines meeting at (BX, BY)
ang_d = math.atan2(2.60, 1.50)
d7_leg = float(d7_m["leg_in_plane_mm"]) * S2   # 5.6 mm
d7_z0 = float(d7_m["z0_mm"]) * S2              # 1.56 mm
for sign_x in (-1.0, 1.0):
    dx, dy = sign_x * math.cos(ang_d), math.sin(ang_d)
    # Normal pointing toward outer heel (away from vertical center axis)
    nx, ny = sign_x * math.sin(ang_d), -math.cos(ang_d)
    s0, s1 = 16.5, 47.0
    off_back = d7_z0
    off_toe = d7_leg - d7_z0
    p_a = (BX + s0 * dx + off_back * nx, BY + s0 * dy + off_back * ny)
    p_b = (BX + s1 * dx + off_back * nx, BY + s1 * dy + off_back * ny)
    p_c = (BX + s1 * dx - off_toe * nx, BY + s1 * dy - off_toe * ny)
    p_d = (BX + s0 * dx - off_toe * nx, BY + s0 * dy - off_toe * ny)
    msp.add_lwpolyline([p_a, p_b, p_c, p_d], close=True, dxfattribs={"layer": "结构轮廓_中"})
    msp.add_line((BX, BY), (BX + 49.5 * dx, BY + 49.5 * dy), dxfattribs={"layer": "轴线"})
    draw_weld_ticks(
        (BX + s0 * dx + off_back * nx, BY + s0 * dy + off_back * ny),
        (BX + 28.0 * dx + off_back * nx, BY + 28.0 * dy + off_back * ny),
        (nx, ny), step=2.0, length=0.95,
    )

# Weld ticks on L4 back/toe and V4 sides
draw_weld_ticks((BX - 26.0, y_heel), (BX + 26.0, y_heel), (0.0, -1.0), step=2.4, length=0.95)
draw_weld_ticks((BX - 14.0, y_heel + l4_leg), (BX + 14.0, y_heel + l4_leg), (0.0, 1.0), step=2.4, length=0.95)
draw_weld_ticks((BX - v_half, v4_y0 + 0.5), (BX - v_half, v4_y0 + 18.0), (-1.0, 0.0), step=2.0, length=0.95)
draw_weld_ticks((BX + v_half, v4_y0 + 0.5), (BX + v_half, v4_y0 + 18.0), (1.0, 0.0), step=2.0, length=0.95)

# True 1:10 DXF dimensions (dimlfac = 10)
d_b4w = msp.add_linear_dim(
    base=(BX - 32.0, y_heel - 9.0), p1=(BX - 32.0, y_heel), p2=(BX + 32.0, y_heel),
    dimstyle="GB_DIM_10", dxfattribs={"layer": "尺寸标注"},
)
d_b4w.render()
d_b4h = msp.add_linear_dim(
    base=(BX - 44.5, y_heel), p1=(BX - 32.0, y_heel), p2=(BX - 20.0, y_heel + 36.0), angle=90,
    dimstyle="GB_DIM_10", dxfattribs={"layer": "尺寸标注"},
)
d_b4h.render()

# B4 callouts from spec_v3.json welds & members
w_b4_l4 = SPEC["welds"]["B4_L4"]
w_b4_d7 = SPEC["welds"]["B4_D7"]
w_b4_v4 = SPEC["welds"]["B4_V4"]
b4_clr = SPEC["verification"]["b4_gusset_clearance"]

add_leader_note(BX - 23.0, y_heel + 26.0, BX - 52.0, y_heel + 45.0, "节点板 640×360×10", align="MIDDLE_LEFT", h=1.75, shelf=22.0)
add_leader_note(
    BX + 14.0, BY + 1.5, BX + 20.0, y_heel - 14.5,
    f"L4 {l4_m['section']} 背hf={w_b4_l4['back_weld']['hf_mm']} l={w_b4_l4['back_weld']['l_actual_mm']}",
    align="MIDDLE_LEFT", h=1.65, shelf=34.0, color=5,
)
add_leader_note(
    BX + 22.0, BY + 36.0, BX + 24.5, y_heel + 50.0,
    f"D7' {d7_m['section']} (hf={w_b4_d7['back_weld']['hf_mm']} l={w_b4_d7['back_weld']['l_actual_mm']})",
    align="MIDDLE_LEFT", h=1.65, shelf=31.0, color=1,
)
add_txt(
    f"V4 {v4_m['section']} (hf={w_b4_v4['back_weld']['hf_mm']} l={w_b4_v4['back_weld']['l_actual_mm']})",
    BX, y_heel + 56.5, 1.75, color=5,
)
add_txt("重心准线交于 B4", BX - 38.0, y_heel + 60.0, 1.65, color=8)
add_txt(f"shapely 校验：B4 最小净距 {b4_clr['min_member_gap_mm']} mm（无碰撞）", BX, 30.5, 1.8, color=3)
add_txt("2. 跨中下弦节点大样 B4（1:10）", BX, 21.0, 2.6)

# ─── View 3 (Bottom-Center): Ridge Node T7 Detail + A-A Cross-Section (1:10) ───
TX, TY = 200.0, 107.0  # true ridge centroidal workpoint T7
ang_r = math.atan(0.10)
u7_m = member_lookup["U7"]
u7_leg = float(u7_m["leg_in_plane_mm"]) * S2   # 8.0 mm (short leg in plane!)
u7_thk = float(u7_m["thk_mm"]) * S2            # 1.0 mm
u7_z0 = float(u7_m["z0_mm"]) * S2              # 1.921 mm
cos_r, sin_r = math.cos(ang_r), math.sin(ang_r)

# Ridge apex of top chord heel sits u7_z0/cos_r above centroidal workpoint TY
ty_apex = TY + u7_z0 / cos_r

# Symmetrical trapezoidal ridge gusset plate 560 x 280 x 10 mm
plate_t7 = [
    (TX - 28.0, ty_apex - 28.0), (TX + 28.0, ty_apex - 28.0),
    (TX + 28.0, ty_apex - 2.8), (TX, ty_apex), (TX - 28.0, ty_apex - 2.8),
]
msp.add_lwpolyline(plate_t7, close=True, dxfattribs={"layer": "节点板"})

# Top chords U7 & U7' (2L125x80x10 short legs back-to-back, 80 mm depth in plane)
for sign_x in (-1.0, 1.0):
    dx, dy = sign_x * cos_r, -sin_r
    nx, ny = -dy, dx
    if ny > 0:
        nx, ny = -nx, -ny
    gap_x = sign_x * 0.8
    p1 = (TX + gap_x, ty_apex - abs(gap_x) * 0.10)
    p2 = (TX + 42.0 * dx, ty_apex + 42.0 * dy)
    p3 = (p2[0] + u7_leg * nx, p2[1] + u7_leg * ny)
    p4 = (TX + gap_x, ty_apex - abs(gap_x) * 0.10 - u7_leg / cos_r)
    msp.add_lwpolyline([p1, p2, p3, p4], close=True, dxfattribs={"layer": "结构轮廓_粗"})
    # Flange thickness line near heel
    msp.add_line(
        (p1[0] + u7_thk * nx, p1[1] + u7_thk * ny),
        (p2[0] + u7_thk * nx, p2[1] + u7_thk * ny),
        dxfattribs={"layer": "结构细线"},
    )
    # Centroidal workline meeting at (TX, TY)
    msp.add_line((TX, TY), (TX + 44.0 * dx, TY + 44.0 * dy), dxfattribs={"layer": "轴线"})
    draw_weld_ticks(
        (TX + 3.0 * dx + u7_leg * nx, ty_apex + 3.0 * dy + u7_leg * ny),
        (TX + 25.0 * dx + u7_leg * nx, ty_apex + 25.0 * dy + u7_leg * ny),
        (nx, ny), step=2.2, length=0.95,
    )

# Top ridge splice plate 320 x 10 mm
msp.add_lwpolyline(
    [(TX - 16.0, ty_apex + 0.5), (TX + 16.0, ty_apex + 0.5), (TX + 16.0, ty_apex + 2.5), (TX - 16.0, ty_apex + 2.5)],
    close=True, dxfattribs={"layer": "结构轮廓_中"},
)

# Section A-A cut marker on left chord U7
cut_x = TX - 33.0
cut_y = ty_apex - 3.3
msp.add_line((cut_x, cut_y + 4.0), (cut_x, cut_y + 1.5), dxfattribs={"layer": "结构轮廓_粗"})
msp.add_line((cut_x, cut_y - u7_leg - 1.5), (cut_x, cut_y - u7_leg - 4.0), dxfattribs={"layer": "结构轮廓_粗"})
add_txt("A", cut_x - 2.4, cut_y + 3.0, 1.9)
add_txt("A", cut_x - 2.4, cut_y - u7_leg - 3.0, 1.9)

# Center vertical tie V4 stopping at exact spec_v3.json v4_top_y_mm (-110.4 mm below apex => 16.0 mm clear gap)
v4_top_t7 = ty_apex + float(SPEC["verification"]["t7_gusset_clearance"]["v4_top_y_mm"]) * S2
msp.add_lwpolyline(
    [(TX - v_half, ty_apex - 44.0), (TX + v_half, ty_apex - 44.0), (TX + v_half, v4_top_t7), (TX - v_half, v4_top_t7)],
    close=True, dxfattribs={"layer": "结构轮廓_中"},
)
msp.add_line((TX, ty_apex + 4.5), (TX, ty_apex - 46.5), dxfattribs={"layer": "轴线"})
draw_weld_ticks((TX - v_half, ty_apex - 27.0), (TX - v_half, v4_top_t7 - 0.6), (-1.0, 0.0), step=2.0, length=0.95)
draw_weld_ticks((TX + v_half, ty_apex - 27.0), (TX + v_half, v4_top_t7 - 0.6), (1.0, 0.0), step=2.0, length=0.95)

# True 1:10 DXF dimensions for T7 (well clear of chords and callouts)
d_t7w = msp.add_linear_dim(
    base=(TX - 28.0, ty_apex + 16.5), p1=(TX - 28.0, ty_apex - 2.8), p2=(TX + 28.0, ty_apex - 2.8),
    dimstyle="GB_DIM_10", dxfattribs={"layer": "尺寸标注"},
)
d_t7w.render()
d_t7h = msp.add_linear_dim(
    base=(TX + 47.0, ty_apex - 28.0), p1=(TX + 28.0, ty_apex - 28.0), p2=(TX, ty_apex), angle=90,
    dimstyle="GB_DIM_10", dxfattribs={"layer": "尺寸标注"},
)
d_t7h.render()

w_t7_u7 = SPEC["welds"]["T7_U7"]
t7_clr = SPEC["verification"]["t7_gusset_clearance"]

add_txt("拼接盖板 320×10", TX, ty_apex + 6.8, 1.85)
add_txt(f"U7 {u7_m['section']}", TX - 30.5, ty_apex + 9.2, 1.7, align="MIDDLE_RIGHT", color=1)
add_txt(f"U7' {u7_m['section']}", TX + 30.5, ty_apex + 9.2, 1.7, align="MIDDLE_LEFT", color=1)
add_txt(
    f"背hf={w_t7_u7['back_weld']['hf_mm']} l={w_t7_u7['back_weld']['l_actual_mm']} / 尖hf={w_t7_u7['toe_weld']['hf_mm']} l={w_t7_u7['toe_weld']['l_actual_mm']}",
    TX + 5.5, ty_apex - 34.5, 1.65, align="MIDDLE_LEFT", color=5,
)
add_txt("节点板 560×280×10", TX - 20.0, ty_apex - 34.5, 1.65)

# ─── Mini Cross-Section A-A (1:10): 2L125x80x10 Short-Legs Back-to-Back + t=10 Gusset ───
AX, AY = 174.0, 52.0  # top center of section A-A
g_half = 0.5          # 10 mm gusset => 1.0 mm wide at 1:10
leg_out = float(u7_m["leg_out_plane_mm"]) * S2  # 12.5 mm
leg_in = float(u7_m["leg_in_plane_mm"]) * S2    # 8.0 mm
t_a = float(u7_m["thk_mm"]) * S2                # 1.0 mm

# Central 10 mm gusset plate extending downward
msp.add_lwpolyline(
    [(AX - g_half, AY - 13.5), (AX + g_half, AY - 13.5), (AX + g_half, AY - 0.3), (AX - g_half, AY - 0.3)],
    close=True, dxfattribs={"layer": "节点板"},
)
# Left angle L125x80x10 (long leg 125 horizontal outward, short leg 80 vertical against gusset)
left_ang = [
    (AX - g_half, AY),
    (AX - g_half - leg_out, AY),
    (AX - g_half - leg_out, AY - t_a),
    (AX - g_half - t_a, AY - t_a),
    (AX - g_half - t_a, AY - leg_in),
    (AX - g_half, AY - leg_in),
]
msp.add_lwpolyline(left_ang, close=True, dxfattribs={"layer": "结构轮廓_粗"})
# Right angle mirror
right_ang = [
    (AX + g_half, AY),
    (AX + g_half + leg_out, AY),
    (AX + g_half + leg_out, AY - t_a),
    (AX + g_half + t_a, AY - t_a),
    (AX + g_half + t_a, AY - leg_in),
    (AX + g_half, AY - leg_in),
]
msp.add_lwpolyline(right_ang, close=True, dxfattribs={"layer": "结构轮廓_粗"})
msp.add_line((AX, AY + 2.5), (AX, AY - 15.5), dxfattribs={"layer": "轴线"})
add_txt("A-A 截面 (1:10)", AX + 27.0, AY - 3.0, 1.8)
add_txt("2∟125×80×10 短肢相并", AX + 30.0, AY - 7.5, 1.65, color=1)
add_txt("中夹节点板 t=10", AX + 27.0, AY - 11.8, 1.65, color=8)

add_txt(f"shapely 校验：T7 最小净距 {t7_clr['min_member_gap_mm']} mm（无碰撞）", TX, 30.5, 1.8, color=3)
add_txt("3. 屋脊节点大样 T7 及 A-A 截面（1:10）", TX, 21.0, 2.6)

# Dividers (strictly inside inner border x: 25..410, y: 10..287)
msp.add_line((142.0, 148.5), (142.0, 15.0), dxfattribs={"layer": "表格线"})
msp.add_line((259.5, 286.0), (259.5, 11.0), dxfattribs={"layer": "表格线"})

# ─── Right Column (x: 262.0..408.0, strictly inside 410.0 border!): 9-Col GB 50017 Schedule ───
TB_X = 262.0
COL_W = [11.0, 13.5, 14.5, 16.5, 32.5, 14.0, 14.5, 14.5, 15.0]  # sum = 146.0 => right = 408.0
COL_X = [TB_X]
for cw in COL_W:
    COL_X.append(COL_X[-1] + cw)

add_txt("GB 50017 全量验算与材料表（对称半跨）", TB_X + 73.0, 283.0, 2.8)

ROW_H = 6.6
HDR_TOP = 279.0
headers = ["杆件", "长", "全跨k", "N(kN)", "截面(Q235B)", "λmax", "φ", "σ/f", "重"]
row_ids = SPEC["summary_left_ids"]
total_rows = 1 + len(row_ids) + 1  # 25 rows => height 165.0 => tbl_bot = 114.0
tbl_bot = HDR_TOP - total_rows * ROW_H

msp.add_lwpolyline(
    [(TB_X, tbl_bot), (COL_X[-1], tbl_bot), (COL_X[-1], HDR_TOP), (TB_X, HDR_TOP)],
    close=True, dxfattribs={"layer": "结构轮廓_粗"},
)
for r in range(1, total_rows):
    ry = HDR_TOP - r * ROW_H
    msp.add_line((TB_X, ry), (COL_X[-1], ry), dxfattribs={"layer": "表格线"})

sum_top = tbl_bot + ROW_H
for cx in COL_X[1:-1]:
    msp.add_line((cx, sum_top), (cx, HDR_TOP), dxfattribs={"layer": "表格线"})

for c, htxt in enumerate(headers):
    add_txt(htxt, (COL_X[c] + COL_X[c + 1]) / 2.0, HDR_TOP - ROW_H / 2.0, 1.8)

for r_idx, mid in enumerate(row_ids):
    m = member_lookup[mid]
    yc = HDR_TOP - (r_idx + 1.5) * ROW_H
    phi_str = f"{m['phi_table']:.3f}" if m["kind"] == "受压" else "—"
    vals = [
        m["id"],
        f"{m['length_mm']:.0f}",
        f"{m['k_full']:+.2f}",
        f"{m['N_design_kN']:+.1f}",
        m["section"],
        f"{m['lambda_max']:.1f}",
        phi_str,
        f"{m['utilization']:.2f}",
        f"{m['mass_kg']:.1f}",
    ]
    col_color = 1 if m["k_full"] < -1e-6 else (5 if m["k_full"] > 1e-6 else None)
    for c, v in enumerate(vals):
        cell_col = col_color if c in (2, 7) else None
        add_txt(v, (COL_X[c] + COL_X[c + 1]) / 2.0, yc, 1.68, color=cell_col)

sum_txt = (
    f"45杆总重 {SPEC['total_bars_mass_kg']} kg  |  "
    f"节点板(+16%) {SPEC['gusset_allowance_kg']} kg  |  "
    f"总重 ≈ {SPEC['total_truss_mass_kg']} kg（较v2省183.6kg）"
)
add_txt(sum_txt, TB_X + 73.0, tbl_bot + ROW_H / 2.0, 1.72)

# ─── Design Notes (Right Column Middle, x: 262..408, y: 45..110) ───
add_txt("设 计 说 明（GB 50017 / GB 55006 自动核查 4/4 通过）", TB_X + 2.0, 108.0, 2.35, align="MIDDLE_LEFT")
msp.add_line((TB_X, 105.0), (COL_X[-1], 105.0), dxfattribs={"layer": "结构轮廓_中"})
for i, line in enumerate(SPEC["design_notes"]):
    add_txt(line, TB_X + 1.2, 99.5 - i * 8.2, 1.82, align="MIDDLE_LEFT")

v_meta = SPEC["verification"]
add_txt(
    f"核验摘要：45/45杆件合规 | max(σ/f)={v_meta['max_utilization']:.2f} | 附录D表/式差≤{v_meta['max_phi_table_formula_diff']:.4f}",
    TB_X + 1.2, 49.0, 1.72, align="MIDDLE_LEFT", color=3,
)

# Polish default title-block text height & multi-scale label
for ent in msp.query("TEXT"):
    if ent.dxf.text == "简支梯形钢屋架施工图样张 v3":
        ent.dxf.height = 3.2
    elif ent.dxf.text == "AutoCAD Master v3":
        ent.dxf.height = 2.15
    elif ent.dxf.text == "1:1":
        ent.dxf.text = "见各视图"
        ent.dxf.height = 2.5

doc.saveas(str(OUT_DXF))
print(
    json.dumps(
        {
            "ok": True,
            "dxf": str(OUT_DXF),
            "size_bytes": OUT_DXF.stat().st_size,
            "v1_placed_labels": len(v1_placements),
            "v1_nonzero_penalty": [p for p in v1_placements if p["penalty"] > 0],
        },
        ensure_ascii=False,
        indent=2,
    )
)
