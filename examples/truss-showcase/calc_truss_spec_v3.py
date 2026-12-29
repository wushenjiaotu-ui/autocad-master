#!/usr/bin/env python3
"""calc_truss_spec_v3.py — Full GB 50017-2017 + closed-form GB/T 706-2016 truss specification generator.

Upgrades over v2:
  1. Closed-form GB/T 706-2016 angle section properties (steel_section_helper + MIT contour integrator).
  2. Real GB 50017-2017 Clause 7.2.1 buckling check using triple-source verified Appendix D tables
     cross-checked against Table D.0.5 formula (|diff| <= 0.001) + Clauses 7.4.6/7.4.7 slenderness limits.
  3. Real GB 50017-2017 Clause 11.2.2 fillet weld sizing for B4 & T7 gusset connections.
  4. Shapely gusset envelope & clearance verification for BOTH B4 and T7 nodes.
  5. Automated design-note compliance audit via gb50017_helper.audit_steel_design_notes().
"""

from __future__ import annotations

import json
import math
import sys
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))
from anastruct import SystemElements
from shapely.geometry import Polygon
import gb50017_helper as gb
import steel_section_helper as ss

OUT_DIR = Path(__file__).resolve().parent
OUT_DIR.mkdir(parents=True, exist_ok=True)

# ─── 1. Geometry & Material Parameters (Task Book #1) ───
SPAN = 21.0
SLOPE = 0.10
H0 = 1.70
H_MID = H0 + (SPAN / 2.0) * SLOPE  # 2.75 m
SAMPLE_NODE_LOAD_KN = 42.0  # Illustrative factored panel load (kN)
GUSSET_THK_MM = 10.0
STEEL_FY_MPA = 235.0
STEEL_F_MPA = 215.0
STEEL_E_MPA = 206000.0
WELD_FFW_MPA = 160.0  # E43 electrode fillet weld design shear strength (MPa)

TOP_NODES = {
    f"T{i}": (round(i * 1.5, 4), round(H0 + min(i * 1.5, SPAN - i * 1.5) * SLOPE, 4))
    for i in range(15)
}
B_XS = [0.0, 1.5, 4.5, 7.5, 10.5, 13.5, 16.5, 19.5, 21.0]
BOT_NODES = {f"B{i}": (x, 0.0) for i, x in enumerate(B_XS)}
NODES = {**TOP_NODES, **BOT_NODES}

MEMBERS: list[tuple[str, str, str, str]] = []
for i in range(14):
    side_idx = i + 1 if i < 7 else 14 - i
    tag = f"U{side_idx}" if i < 7 else f"U{side_idx}'"
    MEMBERS.append((tag, "top_chord", f"T{i}", f"T{i+1}"))
for i in range(8):
    side_idx = i + 1 if i < 4 else 8 - i
    tag = f"L{side_idx}" if i < 4 else f"L{side_idx}'"
    MEMBERS.append((tag, "bot_chord", f"B{i}", f"B{i+1}"))

MEMBERS.append(("V0", "end_vert", "B0", "T0"))
MEMBERS.append(("V0'", "end_vert", "B8", "T14"))

LEFT_WEBS = [
    ("D1", "end_diag", "T0", "B1"),
    ("V1", "sub_vert", "T1", "B1"),
    ("D2", "web_diag", "T2", "B1"),
    ("D3", "web_diag", "T2", "B2"),
    ("V2", "sub_vert", "T3", "B2"),
    ("D4", "web_diag", "T4", "B2"),
    ("D5", "web_diag", "T4", "B3"),
    ("V3", "sub_vert", "T5", "B3"),
    ("D6", "web_diag", "T6", "B3"),
    ("D7", "web_diag", "T6", "B4"),
]
for mid, grp, a, b in LEFT_WEBS:
    MEMBERS.append((mid, grp, a, b))
MEMBERS.append(("V4", "center_vert", "T7", "B4"))


def mirror_node(nid: str) -> str:
    prefix, idx = nid[0], int(nid[1:])
    return f"T{14 - idx}" if prefix == "T" else f"B{8 - idx}"


for mid, grp, a, b in LEFT_WEBS:
    MEMBERS.append((f"{mid}'", grp, mirror_node(a), mirror_node(b)))

assert len(NODES) == 24 and len(MEMBERS) == 45


# ─── 2. anaStruct 2D FEM Solver ───
def solve_truss_case(loads: dict[str, float]) -> tuple[dict[str, float], dict[str, float]]:
    se = SystemElements(EA=STEEL_E_MPA * 20e-4 * 1e3)
    el_map: dict[str, int] = {}
    for mid, _grp, n1, n2 in MEMBERS:
        eid = se.add_truss_element(location=[list(NODES[n1]), list(NODES[n2])])
        el_map[mid] = eid

    nid_b0 = se.find_node_id(NODES["B0"])
    nid_b8 = se.find_node_id(NODES["B8"])
    se.add_support_hinged(node_id=nid_b0)
    se.add_support_roll(node_id=nid_b8, direction=2)

    for nid_name, fy in loads.items():
        if abs(fy) > 0:
            se.point_load(node_id=se.find_node_id(NODES[nid_name]), Fy=fy)

    se.solve()
    forces: dict[str, float] = {}
    for mid, eid in el_map.items():
        res = se.get_element_results(element_id=eid)
        nmax, nmin = float(res["Nmax"]), float(res["Nmin"])
        forces[mid] = nmax if abs(nmax) >= abs(nmin) else nmin

    r0 = se.get_node_results_system(node_id=nid_b0)
    r8 = se.get_node_results_system(node_id=nid_b8)
    reactions = {
        "B0_Fx": round(float(r0.get("Fx", 0.0)), 6),
        "B0_Fy": round(float(r0.get("Fy", 0.0)), 6),
        "B8_Fy": round(float(r8.get("Fy", 0.0)), 6),
        "total_load": round(sum(loads.values()), 6),
    }
    return forces, reactions


full_loads = {f"T{i}": (-0.5 if i in (0, 14) else -1.0) for i in range(15)}
half_l_loads = {f"T{i}": (-0.5 if i in (0, 7) else -1.0) for i in range(8)}
half_r_loads = {f"T{i}": (-0.5 if i in (7, 14) else -1.0) for i in range(7, 15)}

f_full, r_full = solve_truss_case(full_loads)
f_hl, r_hl = solve_truss_case(half_l_loads)
f_hr, r_hr = solve_truss_case(half_r_loads)

max_superpos_err = max(abs(f_full[m[0]] - (f_hl[m[0]] + f_hr[m[0]])) for m in MEMBERS)
eq_err_full = abs(abs(r_full["B0_Fy"]) + abs(r_full["B8_Fy"]) - abs(r_full["total_load"]))
assert max_superpos_err < 1e-6 and eq_err_full < 1e-5


# ─── 3. Effective Lengths (GB 50017-2017 Table 7.4.1) & Real Section Selection ───
def effective_lengths_mm(group: str, length_mm: float) -> tuple[float, float]:
    """Return (l0x_in_plane, l0y_out_of_plane) in mm per GB 50017-2017 Table 7.4.1."""
    if group == "top_chord":
        # Purlins/roof bracing at every 3.0 m (2 panels)
        return (length_mm, 2.0 * length_mm)
    if group == "bot_chord":
        # Bottom chord longitudinal tie every 6.0 m
        return (length_mm, 6000.0)
    if group in ("end_vert", "end_diag"):
        return (length_mm, length_mm)
    # Interior web members (sub-verticals, interior diagonals, center tie)
    return (0.8 * length_mm, length_mm)


# Candidate pools ordered by increasing weight (using closed-form GB/T 706-2016 engine!)
CHORD_TOP_POOL = [
    ("L100x63x7", "short_legs_back_to_back"),
    ("L100x63x8", "short_legs_back_to_back"),
    ("L125x80x8", "short_legs_back_to_back"),
    ("L125x80x10", "short_legs_back_to_back"),
    ("L140x90x10", "short_legs_back_to_back"),
    ("L160x100x10", "short_legs_back_to_back"),
]
CHORD_BOT_POOL = [
    ("L90x6", "back_to_back_equal"),
    ("L90x7", "back_to_back_equal"),
    ("L100x7", "back_to_back_equal"),
    ("L100x8", "back_to_back_equal"),
    ("L110x8", "back_to_back_equal"),
    ("L125x8", "back_to_back_equal"),
]
WEB_POOL = [
    ("L45x4", "back_to_back_equal"),
    ("L50x5", "back_to_back_equal"),
    ("L56x5", "back_to_back_equal"),
    ("L63x5", "back_to_back_equal"),
    ("L70x5", "back_to_back_equal"),
    ("L75x6", "back_to_back_equal"),
    ("L80x6", "back_to_back_equal"),
    ("L90x7", "back_to_back_equal"),
    ("L100x8", "back_to_back_equal"),
]


def select_verified_section(n_design_kn: float, group: str, length_mm: float, *, force_spec: tuple[str, str] | None = None) -> dict[str, Any]:
    """Pick lightest GB/T 706-2016 double angle passing GB 50017-2017 strength, buckling, and slenderness."""
    l0x, l0y = effective_lengths_mm(group, length_mm)
    is_comp = n_design_kn < -1e-6
    lam_limit = 150.0 if is_comp else 350.0
    if force_spec is not None:
        pool = [force_spec]
    elif group == "top_chord":
        pool = CHORD_TOP_POOL
    elif group == "bot_chord":
        pool = CHORD_BOT_POOL
    else:
        pool = WEB_POOL

    chosen = None
    for spec_str, arr in pool:
        single = ss.lookup_gbt706_angle(spec_str)
        dbl = ss.make_double_angle(single, gusset_gap_mm=GUSSET_THK_MM, arrangement=arr)
        lam_x = l0x / dbl.ix_mm
        lam_y = l0y / dbl.iy_mm
        lam_max = max(lam_x, lam_y)
        ctrl_axis = "x" if lam_x >= lam_y else "y"

        if is_comp:
            chk = gb.check_axial_compression(
                n_design_kn,
                dbl.area_mm2,
                l0x,
                l0y,
                dbl.ix_mm,
                dbl.iy_mm,
                section_class="b",
                fy=STEEL_FY_MPA,
                f_MPa=STEEL_F_MPA,
                E=STEEL_E_MPA,
                lambda_limit=lam_limit,
            )
            ok = chk["ok"] and (chk["utilization"] <= 0.95)
            phi_tab = chk["phi_check"]["phi_table"]
            phi_frm = chk["phi_check"]["phi_formula"]
            phi_diff = chk["phi_check"]["abs_diff"]
            sigma = chk["sigma_MPa"]
            util = chk["utilization"]
        else:
            # Axial tension (welded truss -> no bolt hole reduction; net area = gross area)
            phi_tab = 1.0
            phi_frm = 1.0
            phi_diff = 0.0
            sigma = (abs(n_design_kn) * 1000.0) / dbl.area_mm2
            util = sigma / STEEL_F_MPA
            ok = (lam_max <= lam_limit) and (util <= 0.95)

        rec = {
            "section": dbl.name.replace("L", "∟"),
            "arrangement": arr,
            "area_mm2": dbl.area_mm2,
            "kg_per_m": dbl.mass_kg_m,
            "leg_in_plane_mm": single.b_mm if arr == "short_legs_back_to_back" else single.h_mm,
            "leg_out_plane_mm": single.h_mm if arr == "short_legs_back_to_back" else single.b_mm,
            "thk_mm": single.t_mm,
            "z0_mm": dbl.z0_mm,
            "ix_mm": dbl.ix_mm,
            "iy_mm": dbl.iy_mm,
            "l0x_mm": round(l0x, 1),
            "l0y_mm": round(l0y, 1),
            "lambda_x": round(lam_x, 1),
            "lambda_y": round(lam_y, 1),
            "lambda_max": round(lam_max, 1),
            "controlling_axis": ctrl_axis,
            "lambda_limit": lam_limit,
            "phi_table": round(phi_tab, 4),
            "phi_formula": round(phi_frm, 4),
            "phi_diff": round(phi_diff, 6),
            "sigma_MPa": round(sigma, 1),
            "utilization": round(util, 3),
            "code_ok": bool(ok),
        }
        if ok:
            chosen = rec
            break
        chosen = rec
    assert chosen is not None and chosen["code_ok"], f"No passing section for {group} N={n_design_kn}"
    return chosen


# Unified chord sections (realistic steel truss fabrication: uniform top chord & uniform bottom chord!)
max_top_N = min(f_full[m[0]] * SAMPLE_NODE_LOAD_KN for m in MEMBERS if m[1] == "top_chord")
max_top_L = max(math.hypot(NODES[m[3]][0] - NODES[m[2]][0], NODES[m[3]][1] - NODES[m[2]][1]) * 1000.0 for m in MEMBERS if m[1] == "top_chord")
top_chord_template = select_verified_section(max_top_N, "top_chord", max_top_L)
top_spec_key = (top_chord_template["section"].replace("2∟", "L").replace("×", "x"), top_chord_template["arrangement"])

max_bot_N = max(f_full[m[0]] * SAMPLE_NODE_LOAD_KN for m in MEMBERS if m[1] == "bot_chord")
max_bot_L = max(math.hypot(NODES[m[3]][0] - NODES[m[2]][0], NODES[m[3]][1] - NODES[m[2]][1]) * 1000.0 for m in MEMBERS if m[1] == "bot_chord")
bot_chord_template = select_verified_section(max_bot_N, "bot_chord", max_bot_L)
bot_spec_key = (bot_chord_template["section"].replace("2∟", "L").replace("×", "x"), bot_chord_template["arrangement"])

# ─── 4. Compute All 45 Members ───
unique_order = [
    "U1", "U2", "U3", "U4", "U5", "U6", "U7",
    "L1", "L2", "L3", "L4",
    "V0", "D1", "V1", "D2", "D3", "V2", "D4", "D5", "V3", "D6", "D7", "V4",
]
member_records = []
total_mass_kg = 0.0
for mid, grp, n1, n2 in MEMBERS:
    x1, y1 = NODES[n1]
    x2, y2 = NODES[n2]
    length_m = math.hypot(x2 - x1, y2 - y1)
    length_mm = round(length_m * 1000.0, 1)
    kf, khl, khr = f_full[mid], f_hl[mid], f_hr[mid]
    n_des = kf * SAMPLE_NODE_LOAD_KN
    if grp == "top_chord":
        sec = select_verified_section(n_des, grp, length_mm, force_spec=top_spec_key)
    elif grp == "bot_chord":
        sec = select_verified_section(n_des, grp, length_mm, force_spec=bot_spec_key)
    else:
        sec = select_verified_section(n_des, grp, length_mm)
    mass_kg = length_m * sec["kg_per_m"]
    total_mass_kg += mass_kg
    member_records.append({
        "id": mid,
        "group": grp,
        "n1": n1,
        "n2": n2,
        "length_mm": length_mm,
        "k_full": round(kf, 3),
        "k_half_L": round(khl, 3),
        "k_half_R": round(khr, 3),
        "N_design_kN": round(n_des, 2),
        "kind": "受压" if kf < -1e-6 else ("受拉" if kf > 1e-6 else "零杆"),
        "mass_kg": round(mass_kg, 2),
        **sec,
    })

mlookup = {m["id"]: m for m in member_records}


# ─── 5. Fillet Weld Design (GB 50017-2017 §11.2.2 & §11.3.5) ───
def design_angle_fillet_weld(member: dict[str, Any], hf_back: int = 6, hf_toe: int = 6) -> dict[str, Any]:
    """Design side fillet welds (back & toe) for a double-angle member per GB 50017-2017."""
    N_N = abs(member["N_design_kN"]) * 1000.0
    # Force distribution ratio based on centroid position z0 relative to in-plane leg
    leg = member["leg_in_plane_mm"]
    z0 = member["z0_mm"]
    k_back = (leg - z0) / leg
    k_toe = z0 / leg

    def calc_len(k_ratio: float, hf: int) -> dict[str, Any]:
        he = 0.7 * hf
        lw_req = (k_ratio * N_N) / (2.0 * he * WELD_FFW_MPA)  # 2 angles
        lw_min = max(8.0 * hf, 40.0)
        lw_calc = max(lw_req, lw_min)
        l_actual_raw = lw_calc + 2.0 * hf
        l_actual = int(math.ceil(l_actual_raw / 10.0) * 10)  # round up to 10 mm
        lw_actual = l_actual - 2.0 * hf
        tau = (k_ratio * N_N) / (2.0 * he * lw_actual)
        return {
            "hf_mm": hf,
            "k_ratio": round(k_ratio, 3),
            "lw_req_mm": round(lw_req, 1),
            "l_actual_mm": l_actual,
            "lw_actual_mm": lw_actual,
            "tau_MPa": round(tau, 1),
            "util": round(tau / WELD_FFW_MPA, 3),
            "ok": bool(tau <= WELD_FFW_MPA and lw_actual <= 60.0 * hf),
        }

    return {
        "member": member["id"],
        "section": member["section"],
        "N_kN": abs(member["N_design_kN"]),
        "back_weld": calc_len(k_back, hf_back),
        "toe_weld": calc_len(k_toe, hf_toe),
    }


welds = {
    "B4_D7": design_angle_fillet_weld(mlookup["D7"], hf_back=6, hf_toe=6),
    "B4_V4": design_angle_fillet_weld(mlookup["V4"], hf_back=6, hf_toe=6),
    "B4_L4": design_angle_fillet_weld(mlookup["L4"], hf_back=8, hf_toe=6),
    "T7_U7": design_angle_fillet_weld(mlookup["U7"], hf_back=8, hf_toe=6),
}


# ─── 6. Dual-Node Shapely Clearance Verification (B4 & T7) ───
def check_b4_clearance() -> dict[str, Any]:
    l4_leg = mlookup["L4"]["leg_in_plane_mm"]
    v4_leg = mlookup["V4"]["leg_in_plane_mm"]
    d7_leg = mlookup["D7"]["leg_in_plane_mm"]
    d7_l = max(welds["B4_D7"]["back_weld"]["l_actual_mm"], 150)
    plate_w, plate_h = 640.0, 360.0
    plate = Polygon([(-320, 0), (320, 0), (320, 220), (200, 360), (-200, 360), (-320, 220)])
    # Continuous bottom chord L4 across B4 + vertical V4 + diagonals D7/D7'
    chord = Polygon([(-310, 0), (310, 0), (310, l4_leg), (-310, l4_leg)])
    v_start = l4_leg + 25.0
    vert_c = Polygon([(-v4_leg / 2.0, v_start), (v4_leg / 2.0, v_start), (v4_leg / 2.0, 345), (-v4_leg / 2.0, 345)])
    ang = math.atan2(2.60, 1.50)

    def diag_poly(sign_x: float) -> Polygon:
        dx, dy = sign_x * math.cos(ang), math.sin(ang)
        nx, ny = -dy, dx
        w = d7_leg / 2.0
        s0, s1 = 165.0, min(165.0 + d7_l, 325.0)
        return Polygon([
            (s0 * dx - w * nx, s0 * dy - w * ny),
            (s1 * dx - w * nx, s1 * dy - w * ny),
            (s1 * dx + w * nx, s1 * dy + w * ny),
            (s0 * dx + w * nx, s0 * dy + w * ny),
        ])

    parts = {"chord": chord, "vert_c": vert_c, "diag_l": diag_poly(-1.0), "diag_r": diag_poly(1.0)}
    names = list(parts.keys())
    min_gap = math.inf
    collisions = []
    for i in range(len(names)):
        for j in range(i + 1, len(names)):
            d = parts[names[i]].distance(parts[names[j]])
            min_gap = min(min_gap, d)
            if d < 1e-6:
                collisions.append([names[i], names[j]])
    all_inside = all(plate.buffer(0.01).contains(p) for p in parts.values())
    return {
        "node": "B4",
        "plate_size_mm": f"{int(plate_w)}×{int(plate_h)}×{int(GUSSET_THK_MM)}",
        "l4_leg_mm": l4_leg,
        "v4_start_mm": v_start,
        "all_members_inside_plate": bool(all_inside),
        "min_member_gap_mm": round(min_gap, 2),
        "collisions": collisions,
        "ok": bool(all_inside and not collisions and min_gap >= 20.0),
    }


def check_t7_clearance() -> dict[str, Any]:
    u7_leg = mlookup["U7"]["leg_in_plane_mm"]
    v4_leg = mlookup["V4"]["leg_in_plane_mm"]
    plate_w, plate_h = 560.0, 280.0
    ang_r = math.atan(SLOPE)
    plate = Polygon([(-280, -280), (280, -280), (280, -28), (0, 0), (-280, -28)])

    def chord_poly(sign_x: float) -> Polygon:
        dx, dy = sign_x * math.cos(ang_r), -math.sin(ang_r)
        nx, ny = -dy, dx
        if ny > 0:
            nx, ny = -nx, -ny
        gx = sign_x * 8.0  # 16 mm total weld root/splice gap at ridge
        p1 = (gx, -abs(gx) * SLOPE)
        p2 = (265.0 * dx, 265.0 * dy)
        p3 = (p2[0] + u7_leg * nx, p2[1] + u7_leg * ny)
        p4 = (gx, -abs(gx) * SLOPE - u7_leg / math.cos(ang_r))
        return Polygon([p1, p2, p3, p4])

    v_top_y = -(u7_leg / math.cos(ang_r) + 30.0)
    vert_c = Polygon([(-v4_leg / 2.0, -268.0), (v4_leg / 2.0, -268.0), (v4_leg / 2.0, v_top_y), (-v4_leg / 2.0, v_top_y)])
    parts = {"u7_l": chord_poly(-1.0), "u7_r": chord_poly(1.0), "vert_c": vert_c}
    names = list(parts.keys())
    min_gap = math.inf
    collisions = []
    for i in range(len(names)):
        for j in range(i + 1, len(names)):
            d = parts[names[i]].distance(parts[names[j]])
            min_gap = min(min_gap, d)
            if d < 1e-6:
                collisions.append([names[i], names[j]])
    all_inside = all(plate.buffer(0.01).contains(p) for p in parts.values())
    return {
        "node": "T7",
        "plate_size_mm": f"{int(plate_w)}×{int(plate_h)}×{int(GUSSET_THK_MM)}",
        "u7_leg_mm": u7_leg,
        "v4_top_y_mm": round(v_top_y, 1),
        "all_members_inside_plate": bool(all_inside),
        "min_member_gap_mm": round(min_gap, 2),
        "collisions": collisions,
        "ok": bool(all_inside and not collisions and min_gap >= 15.0),
    }


b4_chk = check_b4_clearance()
t7_chk = check_t7_clearance()
assert b4_chk["ok"] and t7_chk["ok"], f"Clearance failed: B4={b4_chk}, T7={t7_chk}"

# ─── 7. Design Notes + Automated GB 50017 / GB 55006 Text Audit ───
DESIGN_NOTES = [
    "1. 依据 GB 50017-2017、GB 55006-2021 及 GB/T 50105 绘示，单位均为 mm。",
    "2. 屋架及节点板钢材均采用 Q235B（f=215 MPa），手工电弧焊采用 E43 型焊条。",
    "3. 对接焊缝质量等级二级（无损检测比例≥20%）；未注明角焊缝焊脚 hf=6 mm，围焊。",
    "4. 钢构件表面喷砂除锈达 Sa2.5 级，涂环氧富锌底漆两道、面漆两道，总干膜厚度≥120 μm。",
    "5. 截面按 GB/T 706-2016 闭式积分计算，全数通过 GB 50017 附录 D 稳定与长细比验算。",
    f"6. B4/T7 节点板净距已过 shapely 碰撞体检（最小净距 {b4_chk['min_member_gap_mm']} / {t7_chk['min_member_gap_mm']} mm）。",
]
notes_audit = gb.audit_steel_design_notes("\n".join(DESIGN_NOTES))
assert all(item["status"] == "pass" for item in notes_audit), f"Notes audit warnings: {notes_audit}"

spec = {
    "version": "v3",
    "project": "简支梯形钢屋架施工图样张（v3 国标全量验算版）",
    "standard": "GB 50017-2017 / GB 55006-2021 / GB/T 50105 / GB/T 706-2016",
    "steel": "Q235B",
    "electrode": "E43",
    "fy_MPa": STEEL_FY_MPA,
    "design_strength_f_MPa": STEEL_F_MPA,
    "weld_ffw_MPa": WELD_FFW_MPA,
    "gusset_thk_mm": GUSSET_THK_MM,
    "geometry": {
        "span_mm": int(SPAN * 1000),
        "slope_label": "1/10",
        "slope": SLOPE,
        "eave_height_mm": int(H0 * 1000),
        "ridge_height_mm": int(H_MID * 1000),
        "node_count": len(NODES),
        "member_count": len(MEMBERS),
        "determinacy_check": f"m={len(MEMBERS)} == 2j-3={2 * len(NODES) - 3}",
    },
    "sample_panel_load_kN": SAMPLE_NODE_LOAD_KN,
    "verification": {
        "solver": "anaStruct 1.7.1 + GB50017 Appendix D (953 verified pts) + MIT closed-form GB/T 706",
        "full_span_reactions_kN": r_full,
        "half_left_reactions_kN": r_hl,
        "half_right_reactions_kN": r_hr,
        "superposition_max_err_kN": round(max_superpos_err, 9),
        "equilibrium_err_kN": round(eq_err_full, 9),
        "max_phi_table_formula_diff": round(max(m["phi_diff"] for m in member_records), 6),
        "max_utilization": round(max(m["utilization"] for m in member_records), 3),
        "all_members_code_ok": all(m["code_ok"] for m in member_records),
        "b4_gusset_clearance": b4_chk,
        "t7_gusset_clearance": t7_chk,
        "design_notes_audit": notes_audit,
    },
    "welds": welds,
    "design_notes": DESIGN_NOTES,
    "nodes_mm": {k: [round(v[0] * 1000, 1), round(v[1] * 1000, 1)] for k, v in NODES.items()},
    "members": member_records,
    "summary_left_ids": unique_order,
    "total_bars_mass_kg": round(total_mass_kg, 1),
    "gusset_allowance_kg": round(total_mass_kg * 0.16, 1),
    "total_truss_mass_kg": round(total_mass_kg * 1.16, 1),
}

out_file = OUT_DIR / "spec_v3.json"
out_file.write_text(json.dumps(spec, ensure_ascii=False, indent=2), encoding="utf-8")

# Compact summary printout
print(json.dumps({
    "ok": True,
    "spec_file": str(out_file),
    "top_chord": top_chord_template["section"],
    "bot_chord": bot_chord_template["section"],
    "all_members_code_ok": spec["verification"]["all_members_code_ok"],
    "max_utilization": spec["verification"]["max_utilization"],
    "max_phi_diff": spec["verification"]["max_phi_table_formula_diff"],
    "b4_clearance": b4_chk,
    "t7_clearance": t7_chk,
    "notes_audit_pass": len(notes_audit),
    "total_bars_mass_kg": spec["total_bars_mass_kg"],
    "total_truss_mass_kg": spec["total_truss_mass_kg"],
    "key_checks": [
        {k: mlookup[mid][k] for k in ("id", "section", "N_design_kN", "lambda_max", "phi_table", "utilization")}
        for mid in ("U5", "U7", "L4", "D1", "D7", "V4")
    ],
}, ensure_ascii=False, indent=2))
