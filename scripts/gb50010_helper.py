#!/usr/bin/env python3
"""gb50010_helper.py — Deterministic GB 50010-2010(2015) RC flexural & shear verification helper.

Eliminates manual unit-conversion mistakes (kN·m vs N·mm, m vs mm) when AI writes calculation scripts.
All inputs use explicit engineering units stated in parameter names (_mm, _kNm, _kN).
"""

from __future__ import annotations

import math
from typing import Any

# GB 50010-2010(2015) Table 4.1.4 (N/mm2 = MPa)
CONCRETE_GRADES: dict[str, dict[str, float]] = {
    "C20": {"fc": 9.6,  "ft": 1.10, "Ec": 2.55e4, "alpha1": 1.0, "beta1": 0.80},
    "C25": {"fc": 11.9, "ft": 1.27, "Ec": 2.80e4, "alpha1": 1.0, "beta1": 0.80},
    "C30": {"fc": 14.3, "ft": 1.43, "Ec": 3.00e4, "alpha1": 1.0, "beta1": 0.80},
    "C35": {"fc": 16.7, "ft": 1.57, "Ec": 3.15e4, "alpha1": 1.0, "beta1": 0.80},
    "C40": {"fc": 19.1, "ft": 1.71, "Ec": 3.25e4, "alpha1": 1.0, "beta1": 0.80},
    "C45": {"fc": 21.1, "ft": 1.80, "Ec": 3.35e4, "alpha1": 1.0, "beta1": 0.80},
    "C50": {"fc": 23.1, "ft": 1.89, "Ec": 3.45e4, "alpha1": 1.0, "beta1": 0.80},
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


def design_rect_beam_flexure(
    M_kNm: float,
    b_mm: float,
    h_mm: float,
    concrete: str = "C30",
    rebar: str = "HRB400",
    a_s_mm: float = 40.0,
    c_mm: float = 25.0,
) -> dict[str, Any]:
    """Single-reinforced rectangular RC beam flexural design per GB 50010-2010(2015) Section 6.2.10."""
    c_key, s_key = concrete.upper(), rebar.upper()
    if c_key not in CONCRETE_GRADES:
        return {"ok": False, "error": f"Unsupported concrete grade '{concrete}'. Supported: {list(CONCRETE_GRADES)}"}
    if s_key not in REBAR_GRADES:
        return {"ok": False, "error": f"Unsupported rebar grade '{rebar}'. Supported: {list(REBAR_GRADES)}"}
    if M_kNm < 0:
        return {"ok": False, "error": f"M_kNm must be >= 0 (got {M_kNm})"}
    if b_mm <= 0 or h_mm <= 0 or a_s_mm < 0 or (h_mm - a_s_mm) <= 0:
        return {"ok": False, "error": f"Invalid beam geometry: b={b_mm}, h={h_mm}, a_s={a_s_mm}"}
    mat_c = CONCRETE_GRADES[c_key]
    mat_s = REBAR_GRADES[s_key]
    fc, ft, alpha1, beta1 = mat_c["fc"], mat_c["ft"], mat_c["alpha1"], mat_c["beta1"]
    fy, xi_b = mat_s["fy"], mat_s["xi_b"]

    h0 = h_mm - a_s_mm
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


if __name__ == "__main__":
    import json
    # Self-test: 6.0m simply supported beam, q=28 kN/m, b=250, h=500, C30/HRB400/HPB300
    M = 28.0 * 6.0**2 / 8.0
    V = 28.0 * 5.76 / 2.0
    print(json.dumps({
        "flexure": design_rect_beam_flexure(M, 250, 500, "C30", "HRB400"),
        "shear": design_rect_beam_shear(V, 250, 500, "C30", "HPB300", n_legs=2, stirrup_d_mm=8, s_mm=150),
    }, ensure_ascii=False, indent=2))
