#!/usr/bin/env python3
"""steel_truss_helper.py — GB 50017-2017 steel truss joint calculation & parametric geometry assertions.

Reuses gb50017_helper.py and steel_section_helper.py to provide deterministic engineering checks:
  1. Angle fillet weld toe/heel force split (0.70/0.30, 0.65/0.35, 0.75/0.25), hf bounds, 2*hf crater deduction
  2. Double-angle stitch plate count & spacing check (<=40*i1 compression / <=80*i1 tension, >=2 plates)
  3. Support bearing node check (concrete local bearing, baseplate bending, stiffener & anchor bolt geometry)
  4. Parametric detail geometry hard assertions:
     - Ink-width margin gusset envelope containment (gusset.contains(weld.buffer(margin)))
     - Ridge gusset top-edge recess below sloped top-chord backs (prevents piercing saddle cover plate)
     - Pairwise adjacent member clearance (>= 20 mm real-world)
     - Continuous member breakline topology (prevents floating closed boxes inside gusset plate)
     - Weld leader & baseline zero-crossing against non-target members and gusset
     - Coupled elevation + cross-section projection builder from a single parameter source
"""

from __future__ import annotations

import json
import math
import sys
from pathlib import Path
from typing import Any

from shapely.geometry import LineString, Point, Polygon

_HERE = str(Path(__file__).resolve().parent)
if _HERE not in sys.path:
    sys.path.insert(0, _HERE)

import gb50017_helper as gb17  # noqa: E402
import steel_section_helper as sec  # noqa: E402

CONCRETE_FC_MPA: dict[str, float] = {
    "C20": 9.6,
    "C25": 11.9,
    "C30": 14.3,
    "C35": 16.7,
    "C40": 19.1,
    "C45": 21.1,
    "C50": 23.1,
}

# GB 50017-2017 Clause 11.2.2 / standard truss angle fillet weld heel/toe force split
ANGLE_WELD_SPLIT: dict[str, tuple[float, float]] = {
    "equal": (0.70, 0.30),
    "back_to_back_equal": (0.70, 0.30),
    "long_legs_back_to_back": (0.65, 0.35),
    "short_legs_back_to_back": (0.75, 0.25),
}

# Two-adjacent-edge supported rectangular plate bending coefficient alpha vs b1/a1 (a1 <= b1)
_TWO_EDGE_ALPHA_TABLE: list[tuple[float, float]] = [
    (1.0, 0.056),
    (1.2, 0.068),
    (1.4, 0.079),
    (1.6, 0.088),
    (1.8, 0.096),
    (2.0, 0.103),
    (2.5, 0.114),
    (3.0, 0.121),
    (4.0, 0.125),
]


def _interp_two_edge_alpha(ratio_b_over_a: float) -> float:
    r = max(1.0, float(ratio_b_over_a))
    if r >= _TWO_EDGE_ALPHA_TABLE[-1][0]:
        return _TWO_EDGE_ALPHA_TABLE[-1][1]
    for i in range(len(_TWO_EDGE_ALPHA_TABLE) - 1):
        r0, a0 = _TWO_EDGE_ALPHA_TABLE[i]
        r1, a1 = _TWO_EDGE_ALPHA_TABLE[i + 1]
        if r0 <= r <= r1:
            return a0 + (a1 - a0) * (r - r0) / (r1 - r0)
    return 0.112


def _round_up_step(val: float, step: float = 5.0) -> float:
    return math.ceil(val / step - 1e-9) * step


def design_angle_fillet_weld(
    N_kN: float,
    angle_spec: str,
    gusset_t_mm: float,
    *,
    arrangement: str = "auto",
    n_angles: int = 2,
    ffw_MPa: float = 160.0,
    hf_heel_mm: float | None = None,
    hf_toe_mm: float | None = None,
    round_step_mm: float = 5.0,
) -> dict[str, Any]:
    """Design side fillet welds at heel (肢背) and toe (肢尖) of single/double angles per GB 50017-2017."""
    single = sec.lookup_gbt706_angle(angle_spec)
    eq = abs(single.h_mm - single.b_mm) < 1e-9
    arr = ("back_to_back_equal" if eq else "short_legs_back_to_back") if arrangement == "auto" else arrangement
    if arr not in ANGLE_WELD_SPLIT:
        raise ValueError(f"Unknown arrangement '{arr}'. Expected one of {list(ANGLE_WELD_SPLIT)}")
    if n_angles not in (1, 2):
        raise ValueError("n_angles must be 1 or 2")
    if gusset_t_mm <= 0 or ffw_MPa <= 0:
        raise ValueError("gusset_t_mm and ffw_MPa must be > 0")

    k_heel, k_toe = ANGLE_WELD_SPLIT[arr]
    t_angle = single.t_mm
    t_max = max(t_angle, float(gusset_t_mm))
    t_min = min(t_angle, float(gusset_t_mm))

    # GB 50017-2017 Clause 11.3.5 weld leg size bounds
    hf_min = max(4.0, math.ceil(1.5 * math.sqrt(t_max)))
    hf_max_general = math.floor(1.2 * t_min)
    hf_max_toe = t_angle if t_angle <= 6.0 else max(4.0, t_angle - 1.0)

    hf1 = float(hf_heel_mm) if hf_heel_mm is not None else min(max(hf_min, 6.0), max(hf_min, hf_max_general))
    hf2 = float(hf_toe_mm) if hf_toe_mm is not None else min(hf1, hf_max_toe)
    hf2 = max(hf2, min(hf_min, hf_max_toe))

    N_abs = abs(float(N_kN))
    N_heel_N = N_abs * 1000.0 * k_heel
    N_toe_N = N_abs * 1000.0 * k_toe

    # Each angle contributes 1 heel weld and 1 toe weld -> total n_angles welds per edge
    lw_heel_calc = N_heel_N / (n_angles * 0.7 * hf1 * ffw_MPa)
    lw_toe_calc = N_toe_N / (n_angles * 0.7 * hf2 * ffw_MPa)

    # Add 2*hf crater deduction & apply GB 50017 min/max constructive limits [max(8*hf, 40), 60*hf]
    lw_heel_min = max(8.0 * hf1, 40.0)
    lw_toe_min = max(8.0 * hf2, 40.0)
    lw_heel_act = _round_up_step(max(lw_heel_calc + 2.0 * hf1, lw_heel_min), round_step_mm)
    lw_toe_act = _round_up_step(max(lw_toe_calc + 2.0 * hf2, lw_toe_min), round_step_mm)

    lw_heel_eff_cap = 60.0 * hf1
    lw_toe_eff_cap = 60.0 * hf2

    hf_heel_ok = hf_min <= hf1 <= max(hf_max_general, hf_min)
    hf_toe_ok = hf_min <= hf2 <= max(hf_max_toe, hf_min)
    len_heel_ok = (lw_heel_act - 2.0 * hf1) <= lw_heel_eff_cap
    len_toe_ok = (lw_toe_act - 2.0 * hf2) <= lw_toe_eff_cap

    return {
        "ok": bool(hf_heel_ok and hf_toe_ok and len_heel_ok and len_toe_ok),
        "angle": single.name,
        "n_angles": n_angles,
        "arrangement": arr,
        "gusset_t_mm": float(gusset_t_mm),
        "N_kN": round(N_abs, 2),
        "ffw_MPa": ffw_MPa,
        "split_coeff": {"heel": k_heel, "toe": k_toe},
        "hf_bounds_mm": {"min": hf_min, "max_general": hf_max_general, "max_toe": hf_max_toe},
        "heel": {
            "N_kN": round(N_heel_N / 1000.0, 2),
            "hf_mm": hf1,
            "lw_calc_mm": round(lw_heel_calc, 1),
            "lw_act_mm": lw_heel_act,
            "lw_eff_max_mm": lw_heel_eff_cap,
            "hf_ok": hf_heel_ok,
            "len_ok": len_heel_ok,
        },
        "toe": {
            "N_kN": round(N_toe_N / 1000.0, 2),
            "hf_mm": hf2,
            "lw_calc_mm": round(lw_toe_calc, 1),
            "lw_act_mm": lw_toe_act,
            "lw_eff_max_mm": lw_toe_eff_cap,
            "hf_ok": hf_toe_ok,
            "len_ok": len_toe_ok,
        },
    }


def check_stitch_plates(
    member_clear_len_mm: float,
    angle_spec: str,
    *,
    is_compression: bool = True,
    arrangement: str = "auto",
    plate_count: int | None = None,
    plate_width_mm: float = 60.0,
) -> dict[str, Any]:
    """Check double-angle stitch plate count & clear spacing per GB 50017-2017 Clause 7.2.4."""
    single = sec.lookup_gbt706_angle(angle_spec)
    eq = abs(single.h_mm - single.b_mm) < 1e-9
    arr = ("back_to_back_equal" if eq else "short_legs_back_to_back") if arrangement == "auto" else arrangement

    # Single-angle radius of gyration i1 about axis parallel to gusset plate (y-axis)
    if arr in ("back_to_back_equal", "long_legs_back_to_back"):
        i1 = single.iz_mm
    elif arr == "short_legs_back_to_back":
        i1 = single.iy_mm
    else:
        i1 = single.i_min_mm

    factor = 40.0 if is_compression else 80.0
    max_spacing = factor * i1
    min_spans = max(1, math.ceil(member_clear_len_mm / max_spacing))
    min_plates = max(2, min_spans - 1) if is_compression else max(2 if member_clear_len_mm > max_spacing else 1, min_spans - 1)

    chosen_count = min_plates if plate_count is None else int(plate_count)
    actual_clear_spacing = (member_clear_len_mm - chosen_count * plate_width_mm) / (chosen_count + 1)
    spacing_ok = actual_clear_spacing <= max_spacing
    count_ok = chosen_count >= (2 if is_compression else 1)

    return {
        "ok": bool(spacing_ok and count_ok),
        "angle": single.name,
        "arrangement": arr,
        "member_type": "compression" if is_compression else "tension",
        "member_clear_len_mm": round(member_clear_len_mm, 1),
        "i1_mm": round(i1, 3),
        "max_spacing_mm": round(max_spacing, 1),
        "min_required_plates": min_plates,
        "plate_count": chosen_count,
        "plate_width_mm": plate_width_mm,
        "actual_clear_spacing_mm": round(actual_clear_spacing, 1),
        "spacing_ok": spacing_ok,
        "count_ok": count_ok,
    }


def design_support_bearing_node(
    R_kN: float,
    B_mm: float,
    L_mm: float,
    t_baseplate_mm: float,
    *,
    concrete_grade: str = "C25",
    beta_l: float = 1.25,
    steel_f_MPa: float = 215.0,
    plate_case: str = "two_edge",
    panel_a_mm: float = 120.0,
    panel_b_mm: float = 180.0,
    stiffener_n: int = 2,
    stiffener_h_mm: float = 180.0,
    stiffener_t_mm: float = 10.0,
    stiffener_hf_mm: float = 6.0,
    ffw_MPa: float = 160.0,
    anchor_d_mm: float = 20.0,
    anchor_edge_mm: float = 45.0,
    anchor_spacing_mm: float = 120.0,
) -> dict[str, Any]:
    """Verify steel truss support bearing node: concrete local bearing, baseplate bending, stiffener & anchor bolts."""
    c_key = concrete_grade.upper()
    if c_key not in CONCRETE_FC_MPA:
        raise ValueError(f"Unsupported concrete grade '{concrete_grade}'")
    fc = CONCRETE_FC_MPA[c_key]
    R_N = abs(float(R_kN)) * 1000.0
    area_bp = float(B_mm) * float(L_mm)
    sigma_c = R_N / area_bp
    sigma_c_allow = beta_l * fc
    concrete_ok = sigma_c <= sigma_c_allow

    # Baseplate bending moment per unit width M (N·mm/mm)
    a1 = min(panel_a_mm, panel_b_mm)
    b1 = max(panel_a_mm, panel_b_mm)
    if plate_case == "cantilever":
        alpha = 0.5
        M_unit = 0.5 * sigma_c * (panel_a_mm ** 2)
    elif plate_case == "two_edge":
        alpha = _interp_two_edge_alpha(b1 / max(a1, 1e-6))
        M_unit = alpha * sigma_c * (a1 ** 2)
    elif plate_case == "three_edge":
        # Conservative upper bound for 3-edge supported panel (free edge = b1)
        alpha = min(0.125, _interp_two_edge_alpha(b1 / max(a1, 1e-6)) * 0.9)
        M_unit = alpha * sigma_c * (a1 ** 2)
    else:
        raise ValueError("plate_case must be 'cantilever', 'two_edge', or 'three_edge'")

    t_req = math.sqrt(6.0 * M_unit / steel_f_MPa)
    baseplate_ok = t_baseplate_mm >= t_req and t_baseplate_mm >= 16.0

    # Stiffener rib vertical shear weld check (2 fillet welds per stiffener of length h - 2*hf)
    lw_stiff = max(10.0, stiffener_h_mm - 2.0 * stiffener_hf_mm)
    R_stiff_share = R_N * 0.5 / max(stiffener_n, 1)
    tau_weld = R_stiff_share / (2.0 * 0.7 * stiffener_hf_mm * lw_stiff)
    stiffener_weld_ok = tau_weld <= ffw_MPa
    stiffener_bearing_sigma = R_stiff_share / max(stiffener_t_mm * (panel_a_mm * 0.8), 1.0)
    stiffener_ok = stiffener_weld_ok and stiffener_bearing_sigma <= steel_f_MPa

    # Anchor bolt constructive spacing (bolt hole d0 ≈ d + 4..6 mm -> check >= 1.5*d0 edge, >= 3*d0 spacing)
    d0 = anchor_d_mm + 5.0
    anchor_edge_ok = anchor_edge_mm >= 1.5 * d0
    anchor_spacing_ok = anchor_spacing_mm >= 3.0 * d0
    anchor_ok = anchor_edge_ok and anchor_spacing_ok

    return {
        "ok": bool(concrete_ok and baseplate_ok and stiffener_ok and anchor_ok),
        "R_kN": round(abs(R_kN), 2),
        "baseplate_mm": [B_mm, L_mm, t_baseplate_mm],
        "concrete_bearing": {
            "grade": c_key,
            "sigma_c_MPa": round(sigma_c, 3),
            "allow_MPa": round(sigma_c_allow, 3),
            "util": round(sigma_c / sigma_c_allow, 4),
            "ok": concrete_ok,
        },
        "baseplate_bending": {
            "plate_case": plate_case,
            "alpha": round(alpha, 4),
            "M_unit_Nmm_per_mm": round(M_unit, 1),
            "t_req_mm": round(t_req, 2),
            "t_provided_mm": t_baseplate_mm,
            "ok": baseplate_ok,
        },
        "stiffener": {
            "count": stiffener_n,
            "tau_weld_MPa": round(tau_weld, 2),
            "ffw_MPa": ffw_MPa,
            "weld_ok": stiffener_weld_ok,
            "ok": stiffener_ok,
        },
        "anchor_bolts": {
            "d_mm": anchor_d_mm,
            "d0_mm": d0,
            "edge_mm": anchor_edge_mm,
            "min_edge_mm": round(1.5 * d0, 1),
            "spacing_mm": anchor_spacing_mm,
            "min_spacing_mm": round(3.0 * d0, 1),
            "ok": anchor_ok,
        },
    }


def compute_ink_margin(
    *,
    thick_lw_mm: float = 0.35,
    mid_lw_mm: float = 0.25,
    clear_white_mm: float = 0.35,
    scale_denom: float = 20.0,
) -> dict[str, float]:
    """Compute required gusset edge margin accounting for printed ink half-widths + clear white gap."""
    paper_margin = thick_lw_mm / 2.0 + mid_lw_mm / 2.0 + clear_white_mm
    real_margin = paper_margin * scale_denom
    return {
        "paper_margin_mm": round(paper_margin, 3),
        "real_margin_mm": round(real_margin, 2),
        "scale_denom": scale_denom,
    }


def _to_poly(geom: Polygon | list[tuple[float, float]]) -> Polygon:
    p = geom if isinstance(geom, Polygon) else Polygon(geom)
    return p if p.is_valid else p.buffer(0)


def assert_gusset_weld_envelope(
    gusset_poly: Polygon | list[tuple[float, float]],
    weld_segments: list[dict[str, Any]],
    *,
    margin_mm: float = 10.0,
    strict: bool = False,
) -> dict[str, Any]:
    """Verify gusset plate encloses every weld segment plus ink/construction margin."""
    gp = _to_poly(gusset_poly)
    violations: list[dict[str, Any]] = []
    for idx, item in enumerate(weld_segments):
        name = str(item.get("name", f"weld_{idx}"))
        p1, p2 = item["p1"], item["p2"]
        seg = LineString([p1, p2])
        req_zone = seg.buffer(margin_mm, cap_style=2) if margin_mm > 0 else seg
        if not gp.contains(req_zone):
            outside = seg.difference(gp)
            protrude = float(outside.length) if not outside.is_empty else 0.0
            min_edge_dist = float(gp.boundary.distance(seg)) if gp.contains(seg) else -protrude
            violations.append({
                "name": name,
                "required_margin_mm": margin_mm,
                "protrude_len_mm": round(protrude, 3),
                "min_edge_dist_mm": round(min_edge_dist, 3),
            })
    res = {"ok": len(violations) == 0, "checked": len(weld_segments), "margin_mm": margin_mm, "violations": violations}
    if strict and not res["ok"]:
        raise AssertionError(f"Gusset weld envelope failed: {violations}")
    return res


def assert_ridge_cover_recess(
    gusset_poly: Polygon | list[tuple[float, float]],
    top_chord_back_lines: list[tuple[tuple[float, float], tuple[float, float]]],
    *,
    min_recess_mm: float = 0.0,
    strict: bool = False,
) -> dict[str, Any]:
    """Ensure every vertex of a ridge/eave gusset stays recessed at or below sloped top-chord back lines."""
    gp = _to_poly(gusset_poly)
    coords = list(gp.exterior.coords)
    violations: list[dict[str, Any]] = []
    for vx, vy in coords:
        for idx, ((x1, y1), (x2, y2)) in enumerate(top_chord_back_lines):
            xmin, xmax = min(x1, x2), max(x1, x2)
            if xmin - 1e-4 <= vx <= xmax + 1e-4 and abs(x2 - x1) > 1e-6:
                y_line = y1 + (y2 - y1) * (vx - x1) / (x2 - x1)
                excess = vy - (y_line - min_recess_mm)
                if excess > 1e-3:
                    violations.append({
                        "vertex": [round(vx, 2), round(vy, 2)],
                        "chord_line_index": idx,
                        "y_limit": round(y_line - min_recess_mm, 2),
                        "excess_mm": round(excess, 2),
                    })
    res = {"ok": len(violations) == 0, "min_recess_mm": min_recess_mm, "violations": violations}
    if strict and not res["ok"]:
        raise AssertionError(f"Ridge gusset protrudes above top chord back: {violations}")
    return res


def assert_member_clearances(
    named_members: dict[str, Polygon | list[tuple[float, float]]],
    *,
    min_clear_mm: float = 20.0,
    ignore_pairs: set[tuple[str, str]] | None = None,
    strict: bool = False,
) -> dict[str, Any]:
    """Pairwise shapely clearance check (>= 20 mm) among named member polygons at a truss joint."""
    polys = {k: _to_poly(v) for k, v in named_members.items()}
    names = list(polys.keys())
    ignored = {tuple(sorted(pair)) for pair in (ignore_pairs or set())}
    violations: list[dict[str, Any]] = []
    for i in range(len(names)):
        for j in range(i + 1, len(names)):
            n1, n2 = names[i], names[j]
            if tuple(sorted((n1, n2))) in ignored:
                continue
            d = float(polys[n1].distance(polys[n2]))
            if d < min_clear_mm - 1e-3:
                inter_area = float(polys[n1].intersection(polys[n2]).area)
                violations.append({
                    "pair": [n1, n2],
                    "distance_mm": round(d, 3),
                    "required_mm": min_clear_mm,
                    "overlap_area_mm2": round(inter_area, 2),
                })
    res = {"ok": len(violations) == 0, "checked_pairs": len(names) * (len(names) - 1) // 2, "violations": violations}
    if strict and not res["ok"]:
        raise AssertionError(f"Member clearance < {min_clear_mm} mm: {violations}")
    return res


def assert_continuous_breaklines(
    gusset_poly: Polygon | list[tuple[float, float]],
    continuous_members: list[dict[str, Any]],
    *,
    min_protrude_mm: float = 5.0,
    strict: bool = False,
) -> dict[str, Any]:
    """Verify continuous members protrude outside the gusset plate and carry explicit breaklines.

    Each item in continuous_members:
      {"name": "D1", "polygon": Polygon|pts, "breakline": [(x1,y1),(x2,y2)] or None}
    """
    gp = _to_poly(gusset_poly)
    violations: list[dict[str, Any]] = []
    for item in continuous_members:
        name = str(item.get("name", "member"))
        mp = _to_poly(item["polygon"])
        outside = mp.difference(gp)
        if outside.is_empty:
            violations.append({"name": name, "reason": "member_trapped_inside_gusset_no_protrusion"})
            continue
        # Measure farthest vertex outside the gusset boundary
        max_out_dist = max((float(gp.distance(Point(x, y))) for x, y in mp.exterior.coords), default=0.0)
        if max_out_dist < min_protrude_mm:
            violations.append({
                "name": name,
                "reason": "protrusion_too_short",
                "max_protrude_mm": round(max_out_dist, 2),
                "min_required_mm": min_protrude_mm,
            })
        bl = item.get("breakline")
        if not bl or len(bl) < 2:
            violations.append({"name": name, "reason": "missing_breakline_segment"})
        else:
            bl_geom = LineString(bl)
            if gp.contains(bl_geom):
                violations.append({"name": name, "reason": "breakline_trapped_inside_gusset"})
    res = {"ok": len(violations) == 0, "checked": len(continuous_members), "violations": violations}
    if strict and not res["ok"]:
        raise AssertionError(f"Continuous member breakline topology failed: {violations}")
    return res


def assert_weld_leader_clear(
    leader_line: LineString | list[tuple[float, float]],
    baseline: LineString | list[tuple[float, float]],
    non_target_members: dict[str, Polygon | list[tuple[float, float]]],
    target_pt: tuple[float, float],
    *,
    start_tol_mm: float = 1.5,
    gusset_poly: Polygon | list[tuple[float, float]] | None = None,
    strict: bool = False,
) -> dict[str, Any]:
    """Assert weld leader does not cross non-target members and baseline stays outside gusset/members."""
    ldr = leader_line if isinstance(leader_line, LineString) else LineString(leader_line)
    base = baseline if isinstance(baseline, LineString) else LineString(baseline)
    ldr_check = ldr.difference(Point(target_pt).buffer(start_tol_mm))

    violations: list[dict[str, Any]] = []
    for name, geom in non_target_members.items():
        mp = _to_poly(geom)
        if not ldr_check.is_empty and ldr_check.intersects(mp):
            violations.append({"kind": "leader_crosses_member", "member": name})
        if base.intersects(mp):
            violations.append({"kind": "baseline_hits_member", "member": name})

    if gusset_poly is not None:
        gp = _to_poly(gusset_poly)
        if base.intersects(gp):
            violations.append({"kind": "baseline_hits_gusset"})

    res = {"ok": len(violations) == 0, "violations": violations}
    if strict and not res["ok"]:
        raise AssertionError(f"Weld symbol leader/baseline collision: {violations}")
    return res


def generate_coupled_splice_views(
    chord_angle_spec: str,
    splice_angle_spec: str,
    gusset_t_mm: float,
    splice_half_len_mm: float,
    *,
    elevation_origin: tuple[float, float] = (0.0, 0.0),
    section_origin_x: float = 450.0,
    seam_gap_mm: float = 2.0,
    chord_protrude_mm: float = 120.0,
) -> dict[str, Any]:
    """Generate synchronized elevation + cross-section geometry for a double-angle chord splice.

    Both views derive from the exact same angle dimensions and gusset thickness, preventing
    contradictions between elevation protrusion and cross-section nesting.
    """
    chord = sec.lookup_gbt706_angle(chord_angle_spec)
    splice = sec.lookup_gbt706_angle(splice_angle_spec)
    ox, oy = elevation_origin
    total_half_x = splice_half_len_mm + chord_protrude_mm
    h_c = chord.h_mm
    t_c = chord.t_mm
    h_s = splice.h_mm
    t_s = splice.t_mm
    half_g = gusset_t_mm / 2.0

    # Elevation view (y=0 at chord bottom outer face, +y upward along vertical leg)
    elev_left_chord = [
        (ox - total_half_x, oy),
        (ox - seam_gap_mm / 2.0, oy),
        (ox - seam_gap_mm / 2.0, oy + h_c),
        (ox - total_half_x, oy + h_c),
    ]
    elev_right_chord = [
        (ox + seam_gap_mm / 2.0, oy),
        (ox + total_half_x, oy),
        (ox + total_half_x, oy + h_c),
        (ox + seam_gap_mm / 2.0, oy + h_c),
    ]
    # Splice angle nested cleanly onto outer faces of chord angles (outside bottom/vertical leg)
    elev_splice = [
        (ox - splice_half_len_mm, oy - t_s),
        (ox + splice_half_len_mm, oy - t_s),
        (ox + splice_half_len_mm, oy - t_s + h_s),
        (ox - splice_half_len_mm, oy - t_s + h_s),
    ]

    # Cross-section view aligned horizontally with elevation (same y-coordinates!)
    sx = ox + section_origin_x
    sec_gusset = [
        (sx - half_g, oy),
        (sx + half_g, oy),
        (sx + half_g, oy + h_c + 40.0),
        (sx - half_g, oy + h_c + 40.0),
    ]
    # Left & right chord L-shapes back-to-back clamping the gusset
    sec_chord_left = [
        (sx - half_g, oy),
        (sx - half_g - chord.b_mm, oy),
        (sx - half_g - chord.b_mm, oy + t_c),
        (sx - half_g - t_c, oy + t_c),
        (sx - half_g - t_c, oy + h_c),
        (sx - half_g, oy + h_c),
    ]
    sec_chord_right = [
        (sx + half_g, oy),
        (sx + half_g + chord.b_mm, oy),
        (sx + half_g + chord.b_mm, oy + t_c),
        (sx + half_g + t_c, oy + t_c),
        (sx + half_g + t_c, oy + h_c),
        (sx + half_g, oy + h_c),
    ]
    # Outer splice angles hugging the outer faces of chord angles (strictly aligned with oy - t_s!)
    sec_splice_left = [
        (sx - half_g - t_c, oy - t_s),
        (sx - half_g - t_c - splice.b_mm, oy - t_s),
        (sx - half_g - t_c - splice.b_mm, oy),
        (sx - half_g - t_c - t_s, oy),
        (sx - half_g - t_c - t_s, oy - t_s + h_s),
        (sx - half_g - t_c, oy - t_s + h_s),
    ]
    sec_splice_right = [
        (sx + half_g + t_c, oy - t_s),
        (sx + half_g + t_c + splice.b_mm, oy - t_s),
        (sx + half_g + t_c + splice.b_mm, oy),
        (sx + half_g + t_c + t_s, oy),
        (sx + half_g + t_c + t_s, oy - t_s + h_s),
        (sx + half_g + t_c, oy - t_s + h_s),
    ]

    return {
        "chord": chord.name,
        "splice": splice.name,
        "gusset_t_mm": gusset_t_mm,
        "y_bounds_aligned": {
            "splice_bottom_y": round(oy - t_s, 3),
            "chord_bottom_y": round(oy, 3),
            "splice_top_y": round(oy - t_s + h_s, 3),
            "chord_top_y": round(oy + h_c, 3),
        },
        "elevation": {
            "left_chord": elev_left_chord,
            "right_chord": elev_right_chord,
            "splice_angle": elev_splice,
            "seam_line": [(ox, oy), (ox, oy + h_c)],
            "left_breakline": [(ox - total_half_x, oy - 15.0), (ox - total_half_x, oy + h_c + 15.0)],
            "right_breakline": [(ox + total_half_x, oy - 15.0), (ox + total_half_x, oy + h_c + 15.0)],
        },
        "section": {
            "gusset": sec_gusset,
            "chord_left": sec_chord_left,
            "chord_right": sec_chord_right,
            "splice_left": sec_splice_left,
            "splice_right": sec_splice_right,
        },
    }


if __name__ == "__main__":
    w = design_angle_fillet_weld(220.0, "L75x6", gusset_t_mm=10.0)
    sp = check_stitch_plates(2400.0, "L75x6", is_compression=True)
    br = design_support_bearing_node(320.0, 260.0, 360.0, 20.0, concrete_grade="C25")
    print(json.dumps({"weld": w, "stitch": sp, "bearing": br}, ensure_ascii=False, indent=2))
