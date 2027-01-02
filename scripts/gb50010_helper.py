#!/usr/bin/env python3
"""gb50010_helper.py — Deterministic GB 50010-2010(2015) RC flexural & shear verification helper.

Eliminates manual unit-conversion mistakes (kN·m vs N·mm, m vs mm) when AI writes calculation scripts.
All inputs use explicit engineering units stated in parameter names (_mm, _kNm, _kN).
"""

from __future__ import annotations

import math
from typing import Any

STANDARD_REF = "GB 50010-2010(2015)"

# GB 50010-2010(2015) Table 4.1.3 & Table 4.1.4 (N/mm2 = MPa)
CONCRETE_GRADES: dict[str, dict[str, float]] = {
    "C20": {"fc": 9.6,  "ft": 1.10, "ftk": 1.54, "Ec": 2.55e4, "alpha1": 1.0, "beta1": 0.80},
    "C25": {"fc": 11.9, "ft": 1.27, "ftk": 1.78, "Ec": 2.80e4, "alpha1": 1.0, "beta1": 0.80},
    "C30": {"fc": 14.3, "ft": 1.43, "ftk": 2.01, "Ec": 3.00e4, "alpha1": 1.0, "beta1": 0.80},
    "C35": {"fc": 16.7, "ft": 1.57, "ftk": 2.20, "Ec": 3.15e4, "alpha1": 1.0, "beta1": 0.80},
    "C40": {"fc": 19.1, "ft": 1.71, "ftk": 2.39, "Ec": 3.25e4, "alpha1": 1.0, "beta1": 0.80},
    "C45": {"fc": 21.1, "ft": 1.80, "ftk": 2.51, "Ec": 3.35e4, "alpha1": 1.0, "beta1": 0.80},
    "C50": {"fc": 23.1, "ft": 1.89, "ftk": 2.64, "Ec": 3.45e4, "alpha1": 1.0, "beta1": 0.80},
}

# GB 50010-2010(2015) Table 4.2.3-1 (N/mm2 = MPa)
REBAR_GRADES: dict[str, dict[str, float]] = {
    "HPB300": {"fy": 270.0, "fyv": 270.0, "Es": 2.10e5, "xi_b": 0.576},
    "HRB335": {"fy": 300.0, "fyv": 300.0, "Es": 2.00e5, "xi_b": 0.550},
    "HRB400": {"fy": 360.0, "fyv": 360.0, "Es": 2.00e5, "xi_b": 0.518},
    "HRB500": {"fy": 435.0, "fyv": 360.0, "Es": 2.00e5, "xi_b": 0.482},
}

COMMON_BAR_DIAMETERS_MM = [12, 14, 16, 18, 20, 22, 25, 28, 32]


def suggest_rebar_options(
    As_req_mm2: float,
    b_mm: float,
    c_mm: float = 25.0,
    stirrup_d_mm: float = 8.0,
    max_bars_one_row: int | None = None,
) -> list[dict[str, Any]]:
    """Suggest practical single-row rebar combinations satisfying As >= As_req and GB 50010 clear spacing."""
    options: list[dict[str, Any]] = []
    avail_w = b_mm - 2.0 * (c_mm + stirrup_d_mm)
    for d in COMMON_BAR_DIAMETERS_MM:
        area_one = math.pi * d * d / 4.0
        for n in range(2, 7):
            if max_bars_one_row and n > max_bars_one_row:
                continue
            As_pro = n * area_one
            if As_pro < As_req_mm2:
                continue
            if As_pro > As_req_mm2 * 1.45 and len(options) >= 3:
                continue
            min_clear = max(25.0, float(d))
            clear_spacing = (avail_w - n * d) / (n - 1) if n > 1 else avail_w
            fits_one_row = clear_spacing >= min_clear
            options.append({
                "spec": f"{n}D{d}",
                "spec_cn": f"{n}\u03a6{d}",
                "n": n,
                "d_mm": d,
                "As_pro_mm2": round(As_pro, 1),
                "margin_pct": round((As_pro / As_req_mm2 - 1.0) * 100.0, 1) if As_req_mm2 > 0 else 0.0,
                "clear_spacing_mm": round(clear_spacing, 1),
                "fits_one_row": fits_one_row,
            })
    options.sort(key=lambda x: (not x["fits_one_row"], x["As_pro_mm2"]))
    return options[:6]


def effective_depth_h0(
    h_mm: float,
    a_s_mm: float = 40.0,
    top_crossing_drop_mm: float = 0.0,
) -> float:
    """Compute effective section depth h0 accounting for optional main/secondary top-bar crossing drop."""
    return float(h_mm) - float(a_s_mm) - max(0.0, float(top_crossing_drop_mm))


def design_rect_beam_flexure(
    M_kNm: float,
    b_mm: float,
    h_mm: float,
    concrete: str = "C30",
    rebar: str = "HRB400",
    a_s_mm: float = 40.0,
    c_mm: float = 25.0,
    top_crossing_drop_mm: float = 0.0,
) -> dict[str, Any]:
    """Single-reinforced rectangular RC beam flexural design per GB 50010-2010(2015) Section 6.2.10."""
    c_key, s_key = concrete.upper(), rebar.upper()
    if c_key not in CONCRETE_GRADES:
        return {"ok": False, "error": f"Unsupported concrete grade '{concrete}'. Supported: {list(CONCRETE_GRADES)}"}
    if s_key not in REBAR_GRADES:
        return {"ok": False, "error": f"Unsupported rebar grade '{rebar}'. Supported: {list(REBAR_GRADES)}"}
    if M_kNm < 0:
        return {"ok": False, "error": f"M_kNm must be >= 0 (got {M_kNm})"}
    eff_as = a_s_mm + max(0.0, float(top_crossing_drop_mm))
    if b_mm <= 0 or h_mm <= 0 or eff_as < 0 or (h_mm - eff_as) <= 0:
        return {"ok": False, "error": f"Invalid beam geometry: b={b_mm}, h={h_mm}, a_s={eff_as}"}
    mat_c = CONCRETE_GRADES[c_key]
    mat_s = REBAR_GRADES[s_key]
    fc, ft, alpha1, beta1 = mat_c["fc"], mat_c["ft"], mat_c["alpha1"], mat_c["beta1"]
    fy, xi_b = mat_s["fy"], mat_s["xi_b"]

    h0 = h_mm - eff_as
    M_Nmm = M_kNm * 1e6
    alpha_s = M_Nmm / (alpha1 * fc * b_mm * h0 * h0)
    alpha_s_max = xi_b * (1.0 - 0.5 * xi_b)

    if alpha_s > alpha_s_max:
        return {
            "ok": False,
            "error": f"alpha_s={alpha_s:.4f} > alpha_s_max={alpha_s_max:.4f} (needs double reinforcement or larger section)",
            "M_kNm": M_kNm,
            "h0_mm": h0,
            "alpha_s": round(alpha_s, 4),
            "alpha_s_max": round(alpha_s_max, 4),
        }

    xi = 1.0 - math.sqrt(1.0 - 2.0 * alpha_s)
    x_mm = xi * h0
    gamma_s = 1.0 - 0.5 * xi
    As_calc = M_Nmm / (fy * gamma_s * h0)

    rho_min = max(0.002, 0.45 * ft / fy)
    As_min = rho_min * b_mm * h_mm
    As_req = max(As_calc, As_min)
    suggestions = suggest_rebar_options(As_req, b_mm=b_mm, c_mm=c_mm)

    return {
        "ok": True,
        "standard_ref": STANDARD_REF,
        "concrete": concrete.upper(),
        "rebar": rebar.upper(),
        "M_kNm": round(M_kNm, 3),
        "b_mm": b_mm,
        "h_mm": h_mm,
        "a_s_mm": a_s_mm,
        "h0_mm": h0,
        "alpha_s": round(alpha_s, 4),
        "alpha_s_max": round(alpha_s_max, 4),
        "xi": round(xi, 4),
        "xi_b": xi_b,
        "x_mm": round(x_mm, 2),
        "gamma_s": round(gamma_s, 4),
        "As_calc_mm2": round(As_calc, 1),
        "rho_min_pct": round(rho_min * 100.0, 3),
        "As_min_mm2": round(As_min, 1),
        "As_req_mm2": round(As_req, 1),
        "recommended_rebar": suggestions[0] if suggestions else None,
        "rebar_options": suggestions,
    }


def design_rect_beam_shear(
    V_kN: float,
    b_mm: float,
    h_mm: float,
    concrete: str = "C30",
    stirrup_grade: str = "HPB300",
    a_s_mm: float = 40.0,
    n_legs: int = 2,
    stirrup_d_mm: int = 8,
    s_mm: int = 150,
    beta_c: float = 1.0,
) -> dict[str, Any]:
    """Rectangular RC beam shear verification under general loads per GB 50010-2010(2015) Section 6.3.4."""
    c_key, sv_key = concrete.upper(), stirrup_grade.upper()
    if c_key not in CONCRETE_GRADES:
        return {"ok": False, "error": f"Unsupported concrete grade '{concrete}'. Supported: {list(CONCRETE_GRADES)}"}
    if sv_key not in REBAR_GRADES:
        return {"ok": False, "error": f"Unsupported stirrup grade '{stirrup_grade}'. Supported: {list(REBAR_GRADES)}"}
    if V_kN < 0:
        return {"ok": False, "error": f"V_kN must be >= 0 (got {V_kN})"}
    if b_mm <= 0 or h_mm <= 0 or a_s_mm < 0 or (h_mm - a_s_mm) <= 0 or s_mm <= 0 or n_legs <= 0 or stirrup_d_mm <= 0:
        return {"ok": False, "error": f"Invalid shear inputs: b={b_mm}, h={h_mm}, a_s={a_s_mm}, n_legs={n_legs}, d={stirrup_d_mm}, s={s_mm}"}
    mat_c = CONCRETE_GRADES[c_key]
    mat_sv = REBAR_GRADES[sv_key]
    fc, ft = mat_c["fc"], mat_c["ft"]
    fyv = mat_sv["fyv"]

    h0 = h_mm - a_s_mm
    hw = h0
    # Section size limit check (hw/b <= 4 -> 0.25*beta_c*fc*b*h0)
    coeff = 0.25 if (hw / b_mm) <= 4.0 else 0.20
    V_max_kN = coeff * beta_c * fc * b_mm * h0 / 1000.0
    section_ok = V_kN <= V_max_kN

    Vc_kN = 0.7 * ft * b_mm * h0 / 1000.0
    needs_calc_stirrups = V_kN > Vc_kN

    Asv1 = math.pi * stirrup_d_mm * stirrup_d_mm / 4.0
    Asv = n_legs * Asv1
    Vsv_kN = fyv * (Asv / s_mm) * h0 / 1000.0
    Vu_kN = Vc_kN + Vsv_kN

    rho_sv = Asv / (b_mm * s_mm)
    rho_sv_min = 0.24 * ft / fyv
    rho_sv_ok = rho_sv >= rho_sv_min

    # GB 50010 Table 9.2.9 max spacing (h > 300 & h <= 500 -> 200mm if V>Vc else 300mm)
    if h_mm <= 300:
        s_max_mm = 150 if needs_calc_stirrups else 200
    elif h_mm <= 500:
        s_max_mm = 200 if needs_calc_stirrups else 300
    elif h_mm <= 800:
        s_max_mm = 250 if needs_calc_stirrups else 350
    else:
        s_max_mm = 300 if needs_calc_stirrups else 400

    s_ok = s_mm <= s_max_mm
    strength_ok = Vu_kN >= V_kN

    return {
        "ok": bool(section_ok and strength_ok and rho_sv_ok and s_ok),
        "standard_ref": STANDARD_REF,
        "V_kN": round(V_kN, 2),
        "V_max_kN": round(V_max_kN, 2),
        "section_ok": section_ok,
        "Vc_kN": round(Vc_kN, 2),
        "needs_calc_stirrups": needs_calc_stirrups,
        "stirrup": f"{n_legs}-D{stirrup_d_mm}@{s_mm}",
        "stirrup_cn": f"\u03a6{stirrup_d_mm}@{s_mm}({n_legs}肢)",
        "Asv_mm2": round(Asv, 1),
        "Vsv_kN": round(Vsv_kN, 2),
        "Vu_kN": round(Vu_kN, 2),
        "strength_ok": strength_ok,
        "rho_sv_pct": round(rho_sv * 100.0, 4),
        "rho_sv_min_pct": round(rho_sv_min * 100.0, 4),
        "rho_sv_ok": rho_sv_ok,
        "s_max_mm": s_max_mm,
        "s_ok": s_ok,
    }


def design_t_beam_flexure(
    M_kNm: float,
    b_mm: float,
    h_mm: float,
    bf_prime_mm: float,
    hf_prime_mm: float,
    concrete: str = "C30",
    rebar: str = "HRB400",
    a_s_mm: float = 40.0,
    c_mm: float = 25.0,
) -> dict[str, Any]:
    """Midspan single-reinforced T-beam flexural design per GB 50010-2010(2015) Section 6.2.11."""
    c_key, s_key = concrete.upper(), rebar.upper()
    if c_key not in CONCRETE_GRADES or s_key not in REBAR_GRADES:
        return {"ok": False, "error": f"Unsupported concrete '{concrete}' or rebar '{rebar}'"}
    if M_kNm < 0 or b_mm <= 0 or h_mm <= 0 or bf_prime_mm < b_mm or hf_prime_mm <= 0 or (h_mm - a_s_mm) <= 0:
        return {"ok": False, "error": "Invalid T-beam dimensions or negative M_kNm"}

    mat_c = CONCRETE_GRADES[c_key]
    mat_s = REBAR_GRADES[s_key]
    fc, ft, alpha1 = mat_c["fc"], mat_c["ft"], mat_c["alpha1"]
    fy, xi_b = mat_s["fy"], mat_s["xi_b"]

    h0 = h_mm - a_s_mm
    M_Nmm = M_kNm * 1e6
    Mf_lim = alpha1 * fc * bf_prime_mm * hf_prime_mm * (h0 - 0.5 * hf_prime_mm)
    alpha_s_max = xi_b * (1.0 - 0.5 * xi_b)

    if M_Nmm <= Mf_lim:
        t_type = "Type-I"
        alpha_s = M_Nmm / (alpha1 * fc * bf_prime_mm * h0 * h0)
        if alpha_s > alpha_s_max:
            return {"ok": False, "t_type": t_type, "error": f"alpha_s={alpha_s:.4f} > alpha_s_max={alpha_s_max:.4f}"}
        xi = 1.0 - math.sqrt(1.0 - 2.0 * alpha_s)
        x_mm = xi * h0
        gamma_s = 1.0 - 0.5 * xi
        As_calc = M_Nmm / (fy * gamma_s * h0)
    else:
        t_type = "Type-II"
        M1 = alpha1 * fc * (bf_prime_mm - b_mm) * hf_prime_mm * (h0 - 0.5 * hf_prime_mm)
        M2 = M_Nmm - M1
        alpha_s = M2 / (alpha1 * fc * b_mm * h0 * h0)
        if alpha_s > alpha_s_max:
            return {
                "ok": False,
                "t_type": t_type,
                "error": f"Web alpha_s={alpha_s:.4f} > alpha_s_max={alpha_s_max:.4f} (needs double rebar or deeper beam)",
                "alpha_s": round(alpha_s, 4),
                "alpha_s_max": round(alpha_s_max, 4),
            }
        xi = 1.0 - math.sqrt(1.0 - 2.0 * alpha_s)
        x_mm = xi * h0
        As_calc = (alpha1 * fc * (bf_prime_mm - b_mm) * hf_prime_mm + alpha1 * fc * b_mm * x_mm) / fy

    # GB 50010 Clause 8.5.1: min reinforcement ratio for T-beam with compression flange uses web b * h
    rho_min = max(0.002, 0.45 * ft / fy)
    As_min = rho_min * b_mm * h_mm
    As_req = max(As_calc, As_min)
    suggestions = suggest_rebar_options(As_req, b_mm=b_mm, c_mm=c_mm)

    return {
        "ok": True,
        "standard_ref": STANDARD_REF,
        "t_type": t_type,
        "concrete": c_key,
        "rebar": s_key,
        "M_kNm": round(M_kNm, 3),
        "Mf_lim_kNm": round(Mf_lim / 1e6, 2),
        "b_mm": b_mm,
        "h_mm": h_mm,
        "bf_prime_mm": bf_prime_mm,
        "hf_prime_mm": hf_prime_mm,
        "h0_mm": h0,
        "xi": round(xi, 4),
        "xi_b": xi_b,
        "x_mm": round(x_mm, 2),
        "As_calc_mm2": round(As_calc, 1),
        "As_min_mm2": round(As_min, 1),
        "As_req_mm2": round(As_req, 1),
        "recommended_rebar": suggestions[0] if suggestions else None,
        "rebar_options": suggestions,
    }


def reduce_support_moment(
    M_center_kNm: float,
    V_kN: float,
    support_width_mm: float,
    *,
    model: str = "linear",
) -> dict[str, Any]:
    """Reduce continuous-beam support centerline moment to column/wall face."""
    b_m = float(support_width_mm) / 1000.0
    factor = 0.5 if model == "linear" else (1.0 / 3.0)
    delta_M = abs(float(V_kN)) * b_m * factor
    sign = -1.0 if M_center_kNm < 0 else 1.0
    M_edge_mag = max(0.0, abs(M_center_kNm) - delta_M)
    return {
        "standard_ref": STANDARD_REF,
        "M_center_kNm": round(M_center_kNm, 3),
        "delta_M_kNm": round(delta_M, 3),
        "M_edge_kNm": round(sign * M_edge_mag, 3),
        "model": model,
        "support_width_mm": support_width_mm,
    }


def plastic_redistribution_moment(
    M_elastic_kNm: float,
    beta_adj: float = 0.15,
    *,
    xi_actual: float | None = None,
) -> dict[str, Any]:
    """Apply plastic moment redistribution factor beta_adj (typically <= 0.20 with xi <= 0.35)."""
    ok_beta = 0.0 <= beta_adj <= 0.20
    ok_xi = True if xi_actual is None else (xi_actual <= 0.35)
    M_adj = M_elastic_kNm * (1.0 - beta_adj)
    return {
        "ok": bool(ok_beta and ok_xi),
        "standard_ref": STANDARD_REF,
        "M_elastic_kNm": round(M_elastic_kNm, 3),
        "beta_adj": beta_adj,
        "M_redistributed_kNm": round(M_adj, 3),
        "xi_limit": 0.35,
        "xi_actual": xi_actual,
        "beta_ok": ok_beta,
        "xi_ok": ok_xi,
    }


def design_beam_shear_with_bent_bars(
    V_kN: float,
    b_mm: float,
    h_mm: float,
    *,
    concrete: str = "C30",
    stirrup_grade: str = "HPB300",
    bent_bar_grade: str = "HRB400",
    a_s_mm: float = 40.0,
    n_legs: int = 2,
    stirrup_d_mm: int = 8,
    s_mm: int = 150,
    n_bent_bars: int = 0,
    bent_d_mm: int = 16,
    bent_angle_deg: float = 45.0,
    beta_c: float = 1.0,
) -> dict[str, Any]:
    """GB 50010-2010(2015) Section 6.3.4/6.3.8 shear check including stirrups + bent-up bars."""
    base = design_rect_beam_shear(
        V_kN, b_mm, h_mm,
        concrete=concrete, stirrup_grade=stirrup_grade, a_s_mm=a_s_mm,
        n_legs=n_legs, stirrup_d_mm=stirrup_d_mm, s_mm=s_mm, beta_c=beta_c,
    )
    if "V_max_kN" not in base:
        return base
    b_key = bent_bar_grade.upper()
    if b_key not in REBAR_GRADES:
        return {"ok": False, "error": f"Unsupported bent_bar_grade '{bent_bar_grade}'"}
    fy_b = REBAR_GRADES[b_key]["fy"]
    Asb = max(0, int(n_bent_bars)) * (math.pi * bent_d_mm * bent_d_mm / 4.0)
    Vsb_kN = 0.8 * fy_b * Asb * math.sin(math.radians(bent_angle_deg)) / 1000.0
    Vu_total = base["Vu_kN"] + Vsb_kN
    strength_ok = Vu_total >= V_kN
    base.update({
        "Asb_mm2": round(Asb, 1),
        "bent_angle_deg": bent_angle_deg,
        "Vsb_kN": round(Vsb_kN, 2),
        "Vu_total_kN": round(Vu_total, 2),
        "strength_ok": strength_ok,
        "ok": bool(base["section_ok"] and strength_ok and base["rho_sv_ok"] and base["s_ok"]),
    })
    return base


def design_hanger_reinforcement(
    F_kN: float,
    h_main_mm: float,
    h_sec_mm: float,
    b_sec_mm: float,
    *,
    stirrup_grade: str = "HPB300",
    hanger_grade: str = "HRB400",
    add_stirrup_count_each_side: int = 3,
    stirrup_n_legs: int = 2,
    stirrup_d_mm: int = 8,
    stirrup_s_mm: int = 50,
    n_hanger_bars: int = 0,
    hanger_d_mm: int = 16,
    hanger_angle_deg: float = 45.0,
) -> dict[str, Any]:
    """GB 50010-2010(2015) Clause 9.2.11 additional transverse stirrups & hanger bars at main/secondary beam junction."""
    sv_key, hg_key = stirrup_grade.upper(), hanger_grade.upper()
    if sv_key not in REBAR_GRADES or hg_key not in REBAR_GRADES:
        return {"ok": False, "error": "Unsupported rebar grade"}
    fyv = REBAR_GRADES[sv_key]["fyv"]
    fy_h = REBAR_GRADES[hg_key]["fy"]
    h1 = max(0.0, float(h_main_mm) - float(h_sec_mm))
    s_zone = 2.0 * h1 + 3.0 * float(b_sec_mm)
    max_fit_each_side = int(math.floor((s_zone - float(b_sec_mm)) / (2.0 * max(stirrup_s_mm, 1.0))))
    m_total = 2 * max(0, int(add_stirrup_count_each_side))

    Asv1 = math.pi * stirrup_d_mm * stirrup_d_mm / 4.0
    F_stirrup_kN = m_total * stirrup_n_legs * Asv1 * fyv / 1000.0

    Asb1 = math.pi * hanger_d_mm * hanger_d_mm / 4.0
    F_hanger_kN = 2.0 * max(0, int(n_hanger_bars)) * Asb1 * fy_h * math.sin(math.radians(hanger_angle_deg)) / 1000.0

    F_cap_kN = F_stirrup_kN + F_hanger_kN
    zone_ok = add_stirrup_count_each_side <= max_fit_each_side
    cap_ok = F_cap_kN >= abs(F_kN)
    return {
        "ok": bool(cap_ok and zone_ok),
        "standard_ref": STANDARD_REF,
        "F_kN": round(abs(F_kN), 2),
        "h1_mm": round(h1, 1),
        "effective_zone_s_mm": round(s_zone, 1),
        "add_stirrups_total": m_total,
        "max_fit_each_side": max_fit_each_side,
        "zone_ok": zone_ok,
        "F_stirrup_kN": round(F_stirrup_kN, 2),
        "F_hanger_kN": round(F_hanger_kN, 2),
        "F_capacity_kN": round(F_cap_kN, 2),
        "capacity_ok": cap_ok,
    }


def check_crack_width_gb50010(
    Mq_kNm: float,
    b_mm: float,
    h_mm: float,
    As_mm2: float,
    d_eq_mm: float,
    *,
    concrete: str = "C30",
    rebar: str = "HRB400",
    c_s_mm: float = 25.0,
    a_s_mm: float = 40.0,
    alpha_cr: float = 1.9,
    v_i: float = 1.0,
    w_lim_mm: float = 0.30,
) -> dict[str, Any]:
    """GB 50010-2010(2015) Clause 7.1.2 maximum crack width w_max verification for flexural RC beams."""
    c_key, s_key = concrete.upper(), rebar.upper()
    if c_key not in CONCRETE_GRADES or s_key not in REBAR_GRADES:
        return {"ok": False, "error": "Unsupported concrete or rebar grade"}
    ftk = CONCRETE_GRADES[c_key]["ftk"]
    Es = REBAR_GRADES[s_key]["Es"]
    h0 = h_mm - a_s_mm
    c_s = min(65.0, max(20.0, float(c_s_mm)))
    A_te = 0.5 * b_mm * h_mm
    rho_te = max(0.01, As_mm2 / A_te)
    sigma_sq = (abs(Mq_kNm) * 1e6) / (0.87 * h0 * As_mm2)
    psi_raw = 1.1 - 0.65 * ftk / max(rho_te * sigma_sq, 1e-6)
    psi = min(1.0, max(0.2, psi_raw))
    w_max = alpha_cr * psi * (sigma_sq / Es) * (1.9 * c_s + 0.08 * (d_eq_mm / max(v_i, 0.1)) / rho_te)
    ok = w_max <= w_lim_mm
    res: dict[str, Any] = {
        "ok": ok,
        "standard_ref": STANDARD_REF,
        "Mq_kNm": round(abs(Mq_kNm), 3),
        "sigma_sq_MPa": round(sigma_sq, 2),
        "rho_te": round(rho_te, 5),
        "psi": round(psi, 4),
        "d_eq_mm": d_eq_mm,
        "w_max_mm": round(w_max, 4),
        "w_lim_mm": w_lim_mm,
    }
    if not ok:
        res["hint"] = "Crack width exceeds limit; note that increasing bar diameter d_eq INCREASES w_max—prefer more smaller-diameter bars."
    return res


def check_deflection_gb50010(
    Mq_kNm: float,
    Mk_kNm: float,
    span_l0_mm: float,
    b_mm: float,
    h_mm: float,
    As_mm2: float,
    *,
    concrete: str = "C30",
    rebar: str = "HRB400",
    a_s_mm: float = 40.0,
    gamma_f_prime: float = 0.0,
    As_prime_mm2: float = 0.0,
    alpha_f: float = 5.0 / 48.0,
    deflection_limit_denom: float = 200.0,
) -> dict[str, Any]:
    """GB 50010-2010(2015) Clause 7.2.3~7.2.5 flexural stiffness Bs/B and deflection f verification."""
    c_key, s_key = concrete.upper(), rebar.upper()
    if c_key not in CONCRETE_GRADES or s_key not in REBAR_GRADES:
        return {"ok": False, "error": "Unsupported concrete or rebar grade"}
    Ec = CONCRETE_GRADES[c_key]["Ec"]
    ftk = CONCRETE_GRADES[c_key]["ftk"]
    Es = REBAR_GRADES[s_key]["Es"]
    h0 = h_mm - a_s_mm
    rho = As_mm2 / (b_mm * h0)
    alpha_E = Es / Ec

    A_te = 0.5 * b_mm * h_mm
    rho_te = max(0.01, As_mm2 / A_te)
    sigma_sk = (abs(Mk_kNm) * 1e6) / (0.87 * h0 * As_mm2)
    psi = min(1.0, max(0.2, 1.1 - 0.65 * ftk / max(rho_te * sigma_sk, 1e-6)))

    Bs = (Es * As_mm2 * h0 * h0) / (1.15 * psi + 0.2 + (6.0 * alpha_E * rho) / (1.0 + 3.5 * gamma_f_prime))
    # Long-term creep factor theta (GB 50010 Table 7.2.5: 2.0 when rho'=0, down to 1.6 when rho'=rho)
    ratio_comp = min(1.0, max(0.0, As_prime_mm2 / max(As_mm2, 1e-6)))
    theta = 2.0 - 0.4 * ratio_comp
    B_long = (abs(Mk_kNm) / max(abs(Mq_kNm) * (theta - 1.0) + abs(Mk_kNm), 1e-6)) * Bs if Mk_kNm > 0 else (Bs / theta)

    f_mm = alpha_f * (abs(Mk_kNm) * 1e6) * (span_l0_mm ** 2) / max(B_long, 1e-6)
    f_lim_mm = span_l0_mm / deflection_limit_denom
    return {
        "ok": bool(f_mm <= f_lim_mm),
        "standard_ref": STANDARD_REF,
        "span_l0_mm": span_l0_mm,
        "Bs_Nmm2": round(Bs, 1),
        "B_long_Nmm2": round(B_long, 1),
        "theta": round(theta, 3),
        "f_mm": round(f_mm, 3),
        "f_lim_mm": round(f_lim_mm, 3),
        "ratio": f"l0/{round(span_l0_mm / max(f_mm, 1e-6), 1)}",
    }


def assert_resisting_moment_envelope(
    x_stations: list[float],
    M_env_kNm: list[float],
    M_r_kNm: list[float],
    *,
    tol_kNm: float = 1e-3,
    strict: bool = False,
) -> dict[str, Any]:
    """Assert |M_r(x)| >= |M_env(x)| at every station along a beam span (same sign envelope)."""
    if not (len(x_stations) == len(M_env_kNm) == len(M_r_kNm)) or not x_stations:
        raise ValueError("x_stations, M_env_kNm, and M_r_kNm must be non-empty equal-length lists")
    violations: list[dict[str, Any]] = []
    min_margin = float("inf")
    for x, me, mr in zip(x_stations, M_env_kNm, M_r_kNm):
        margin = abs(mr) - abs(me)
        min_margin = min(min_margin, margin)
        if margin < -tol_kNm:
            violations.append({
                "x": round(float(x), 3),
                "M_env_kNm": round(float(me), 3),
                "M_r_kNm": round(float(mr), 3),
                "deficit_kNm": round(-margin, 3),
            })
    res = {
        "ok": len(violations) == 0,
        "standard_ref": STANDARD_REF,
        "stations_checked": len(x_stations),
        "min_margin_kNm": round(min_margin, 3),
        "violations": violations,
    }
    if strict and not res["ok"]:
        raise AssertionError(f"Resisting moment envelope violated at {len(violations)} stations: {violations[:5]}")
    return res


def assert_envelope_labels_disjoint(
    label_boxes: list[dict[str, Any]],
    curve_polylines: list[list[tuple[float, float]]],
    cutoff_lines: list[tuple[tuple[float, float], tuple[float, float]]] | None = None,
    *,
    pad_mm: float = 0.0,
    strict: bool = False,
) -> dict[str, Any]:
    """Verify M_env/M_r numeric label boxes are disjoint from moment curves and cutoff alignment dashed lines.

    Each item in label_boxes: {"text": str, "bbox": (x0, y0, x1, y1)}
    """
    from shapely.geometry import LineString, box as shapely_box

    geoms: list[tuple[str, LineString]] = []
    for idx, pts in enumerate(curve_polylines):
        if len(pts) >= 2:
            geoms.append((f"curve_{idx}", LineString(pts)))
    for idx, (p1, p2) in enumerate(cutoff_lines or []):
        geoms.append((f"cutoff_{idx}", LineString([p1, p2])))

    violations: list[dict[str, Any]] = []
    for item in label_boxes:
        x0, y0, x1, y1 = item["bbox"]
        tb = shapely_box(x0 - pad_mm, y0 - pad_mm, x1 + pad_mm, y1 + pad_mm)
        for gname, line in geoms:
            if tb.intersects(line):
                violations.append({"text": str(item.get("text", "")), "hit": gname})
    res = {
        "ok": len(violations) == 0,
        "standard_ref": STANDARD_REF,
        "checked_labels": len(label_boxes),
        "violations": violations,
    }
    if strict and not res["ok"]:
        raise AssertionError(f"Envelope label collisions detected: {violations[:5]}")
    return res


def compute_bent_bar_segments(
    x_start_mm: float,
    x_end_mm: float,
    y_bot_mm: float,
    y_top_mm: float,
    bends: list[dict[str, Any]],
    *,
    bar_id: str = "",
    left_hook_mm: float = 0.0,
    right_hook_mm: float = 0.0,
) -> dict[str, Any]:
    """Derive exact bent-up bar vertices and per-segment lengths from a single spec source.

    Each entry in ``bends`` specifies only the bottom bend point ``x_bot_mm`` plus either
    ``bend_dx_mm`` or ``angle_deg`` (default 45 deg) and ``direction`` ('left' or 'right').
    Top bend points and diagonal/horizontal segment lengths are derived deterministically
    so beam elevation and unfolded bar detail share one single source of truth.
    """
    xs = float(x_start_mm)
    xe = float(x_end_mm)
    yb = float(y_bot_mm)
    yt = float(y_top_mm)
    if xe <= xs:
        raise ValueError(f"x_end_mm ({xe}) must be > x_start_mm ({xs})")
    if yt <= yb:
        raise ValueError(f"y_top_mm ({yt}) must be > y_bot_mm ({yb})")
    dy = yt - yb

    parsed_bends: list[dict[str, Any]] = []
    for idx, b in enumerate(bends):
        direction = str(b.get("direction", "")).strip().lower()
        if direction not in ("left", "right"):
            raise ValueError(f"bends[{idx}].direction must be 'left' or 'right', got '{direction}'")
        xb = float(b["x_bot_mm"])
        if b.get("bend_dx_mm") is not None:
            dx = float(b["bend_dx_mm"])
            if dx <= 0.0:
                raise ValueError(f"bends[{idx}].bend_dx_mm must be > 0")
            angle = math.degrees(math.atan2(dy, dx))
        else:
            angle = float(b.get("angle_deg", 45.0))
            if not (5.0 <= angle <= 85.0):
                raise ValueError(f"bends[{idx}].angle_deg must be in [5, 85]")
            dx = dy / math.tan(math.radians(angle))
        xt = xb - dx if direction == "left" else xb + dx
        diag_len = math.hypot(dx, dy)
        parsed_bends.append({
            "direction": direction,
            "x_bot_mm": round(xb, 2),
            "y_bot_mm": round(yb, 2),
            "x_top_mm": round(xt, 2),
            "y_top_mm": round(yt, 2),
            "bend_dx_mm": round(dx, 2),
            "bend_dy_mm": round(dy, 2),
            "diag_len_mm": round(diag_len, 2),
            "angle_deg": round(angle, 2),
            "_xb": xb,
            "_xt": xt,
        })

    # Build ordered vertices from left to right
    raw_pts: list[tuple[str, float, float]] = []
    if len(parsed_bends) == 0:
        raw_pts = [("start", xs, yb), ("end", xe, yb)]
        seg_meta = [("bottom_horiz", "horiz_bot")]
    elif len(parsed_bends) == 1:
        b0 = parsed_bends[0]
        if b0["direction"] == "left":
            if not (xs <= b0["_xt"] < b0["_xb"] <= xe):
                raise ValueError(f"Invalid left-bend geometry: xs={xs}, xt={b0['_xt']}, xb={b0['_xb']}, xe={xe}")
            raw_pts = [
                ("start", xs, yt),
                ("left_top_bend", b0["_xt"], yt),
                ("left_bot_bend", b0["_xb"], yb),
                ("end", xe, yb),
            ]
            seg_meta = [
                ("left_top_horiz", "horiz_top"),
                ("left_diag", "diag"),
                ("bottom_horiz", "horiz_bot"),
            ]
        else:
            if not (xs <= b0["_xb"] < b0["_xt"] <= xe):
                raise ValueError(f"Invalid right-bend geometry: xs={xs}, xb={b0['_xb']}, xt={b0['_xt']}, xe={xe}")
            raw_pts = [
                ("start", xs, yb),
                ("right_bot_bend", b0["_xb"], yb),
                ("right_top_bend", b0["_xt"], yt),
                ("end", xe, yt),
            ]
            seg_meta = [
                ("bottom_horiz", "horiz_bot"),
                ("right_diag", "diag"),
                ("right_top_horiz", "horiz_top"),
            ]
    elif len(parsed_bends) == 2:
        b_sorted = sorted(parsed_bends, key=lambda item: item["_xb"])
        bl, br = b_sorted[0], b_sorted[1]
        if bl["direction"] != "left" or br["direction"] != "right":
            raise ValueError("Two-bend bar must have left bend direction='left' and right bend direction='right'")
        if not (xs <= bl["_xt"] < bl["_xb"] <= br["_xb"] < br["_xt"] <= xe):
            raise ValueError(
                f"Invalid two-bend geometry: xs={xs}, xtL={bl['_xt']}, xbL={bl['_xb']}, "
                f"xbR={br['_xb']}, xtR={br['_xt']}, xe={xe}"
            )
        raw_pts = [
            ("start", xs, yt),
            ("left_top_bend", bl["_xt"], yt),
            ("left_bot_bend", bl["_xb"], yb),
            ("right_bot_bend", br["_xb"], yb),
            ("right_top_bend", br["_xt"], yt),
            ("end", xe, yt),
        ]
        seg_meta = [
            ("left_top_horiz", "horiz_top"),
            ("left_diag", "diag"),
            ("bottom_horiz", "horiz_bot"),
            ("right_diag", "diag"),
            ("right_top_horiz", "horiz_top"),
        ]
    else:
        raise ValueError("compute_bent_bar_segments supports 0, 1, or 2 bends per bar")

    # Optional vertical end hooks (downward from top bar end, upward from bottom bar end)
    pts_coords: list[tuple[float, float]] = [(x, y) for _, x, y in raw_pts]
    names_kinds = list(seg_meta)
    if float(left_hook_mm) > 0.0:
        sx, sy = pts_coords[0]
        hy = sy - float(left_hook_mm) if abs(sy - yt) < 1e-6 else sy + float(left_hook_mm)
        pts_coords.insert(0, (sx, hy))
        names_kinds.insert(0, ("left_hook", "hook"))
    if float(right_hook_mm) > 0.0:
        ex, ey = pts_coords[-1]
        hy = ey - float(right_hook_mm) if abs(ey - yt) < 1e-6 else ey + float(right_hook_mm)
        pts_coords.append((ex, hy))
        names_kinds.append(("right_hook", "hook"))

    segments: list[dict[str, Any]] = []
    total_len = 0.0
    for idx, (seg_name, seg_kind) in enumerate(names_kinds):
        p1 = pts_coords[idx]
        p2 = pts_coords[idx + 1]
        sdx = p2[0] - p1[0]
        sdy = p2[1] - p1[1]
        slen = math.hypot(sdx, sdy)
        if slen <= 1e-6:
            continue
        total_len += slen
        segments.append({
            "name": seg_name,
            "kind": seg_kind,
            "p1": [round(p1[0], 2), round(p1[1], 2)],
            "p2": [round(p2[0], 2), round(p2[1], 2)],
            "dx_mm": round(sdx, 2),
            "dy_mm": round(sdy, 2),
            "length_mm": round(slen, 2),
        })

    clean_bends = [{k: v for k, v in b.items() if not k.startswith("_")} for b in parsed_bends]
    return {
        "ok": True,
        "standard_ref": STANDARD_REF,
        "bar_id": str(bar_id),
        "points": [[round(x, 2), round(y, 2)] for x, y in pts_coords],
        "bend_points": clean_bends,
        "segments": segments,
        "segment_lengths_mm": [s["length_mm"] for s in segments],
        "total_length_mm": round(total_len, 2),
    }


def _extract_bar_segments(bar_or_segments: dict[str, Any] | list[dict[str, Any]]) -> list[dict[str, Any]]:
    if isinstance(bar_or_segments, dict):
        segs = bar_or_segments.get("segments")
        if not isinstance(segs, list):
            raise ValueError("Expected dict containing 'segments' list")
        return segs
    return list(bar_or_segments)


def assert_elevation_detail_bar_sync(
    elevation_bar: dict[str, Any] | list[dict[str, Any]],
    detail_bar: dict[str, Any] | list[dict[str, Any]],
    *,
    tol_mm: float = 1.0,
    check_vectors: bool = True,
    require_x_aligned: bool = False,
    strict: bool = False,
) -> dict[str, Any]:
    """Assert per-segment length and geometry sync between elevation bar and unfolded bar detail.

    Blocks total-length-preserving wrong-segment errors (e.g. shortening left top leg by 100 mm
    while lengthening right top leg by 100 mm so the total sum still matches).
    """
    elev_segs = _extract_bar_segments(elevation_bar)
    det_segs = _extract_bar_segments(detail_bar)

    def _seg_len(s: dict[str, Any]) -> float:
        if "length_mm" in s and s["length_mm"] is not None:
            return float(s["length_mm"])
        p1, p2 = s["p1"], s["p2"]
        return math.hypot(float(p2[0]) - float(p1[0]), float(p2[1]) - float(p1[1]))

    def _seg_dxy(s: dict[str, Any]) -> tuple[float, float] | None:
        if "dx_mm" in s and "dy_mm" in s and s["dx_mm"] is not None and s["dy_mm"] is not None:
            return (float(s["dx_mm"]), float(s["dy_mm"]))
        if "p1" in s and "p2" in s:
            return (float(s["p2"][0]) - float(s["p1"][0]), float(s["p2"][1]) - float(s["p1"][1]))
        return None

    total_elev = sum(_seg_len(s) for s in elev_segs)
    total_det = sum(_seg_len(s) for s in det_segs)
    total_diff = abs(total_elev - total_det)

    violations: list[dict[str, Any]] = []
    if len(elev_segs) != len(det_segs):
        violations.append({
            "kind": "segment_count_mismatch",
            "elevation_count": len(elev_segs),
            "detail_count": len(det_segs),
        })
    else:
        for idx, (se, sd) in enumerate(zip(elev_segs, det_segs)):
            name = str(se.get("name") or sd.get("name") or f"seg_{idx}")
            le, ld = _seg_len(se), _seg_len(sd)
            if abs(le - ld) > float(tol_mm) + 1e-6:
                violations.append({
                    "index": idx,
                    "name": name,
                    "kind": "segment_length_mismatch",
                    "elevation_mm": round(le, 2),
                    "detail_mm": round(ld, 2),
                    "diff_mm": round(abs(le - ld), 2),
                })
            if se.get("kind") and sd.get("kind") and se["kind"] != sd["kind"]:
                violations.append({
                    "index": idx,
                    "name": name,
                    "kind": "segment_type_mismatch",
                    "elevation_kind": se["kind"],
                    "detail_kind": sd["kind"],
                })
            if check_vectors:
                ve, vd = _seg_dxy(se), _seg_dxy(sd)
                if ve is not None and vd is not None:
                    if abs(ve[0] - vd[0]) > float(tol_mm) + 1e-6 or abs(ve[1] - vd[1]) > float(tol_mm) + 1e-6:
                        violations.append({
                            "index": idx,
                            "name": name,
                            "kind": "segment_vector_mismatch",
                            "elevation_dxy": [round(ve[0], 2), round(ve[1], 2)],
                            "detail_dxy": [round(vd[0], 2), round(vd[1], 2)],
                        })
            if require_x_aligned and ("p1" in se and "p2" in se and "p1" in sd and "p2" in sd):
                x1_err = abs(float(se["p1"][0]) - float(sd["p1"][0]))
                x2_err = abs(float(se["p2"][0]) - float(sd["p2"][0]))
                if x1_err > float(tol_mm) + 1e-6 or x2_err > float(tol_mm) + 1e-6:
                    violations.append({
                        "index": idx,
                        "name": name,
                        "kind": "segment_x_alignment_mismatch",
                        "x1_err_mm": round(x1_err, 2),
                        "x2_err_mm": round(x2_err, 2),
                    })

    ok = len(violations) == 0
    res = {
        "ok": ok,
        "standard_ref": STANDARD_REF,
        "checked_segments": min(len(elev_segs), len(det_segs)),
        "total_elevation_mm": round(total_elev, 2),
        "total_detail_mm": round(total_det, 2),
        "total_diff_mm": round(total_diff, 2),
        "total_preserved_segment_mismatch": bool((not ok) and total_diff <= float(tol_mm) + 1e-6),
        "violations": violations,
    }
    if strict and not ok:
        raise AssertionError(f"Elevation vs detail bent-bar segment sync failed: {res}")
    return res


if __name__ == "__main__":
    import json
    # Self-test: 6.0m simply supported beam, q=28 kN/m, b=250, h=500, C30/HRB400/HPB300
    M = 28.0 * 6.0**2 / 8.0
    V = 28.0 * 5.76 / 2.0
    print(json.dumps({
        "flexure": design_rect_beam_flexure(M, 250, 500, "C30", "HRB400"),
        "shear": design_rect_beam_shear(V, 250, 500, "C30", "HPB300", n_legs=2, stirrup_d_mm=8, s_mm=150),
    }, ensure_ascii=False, indent=2))
