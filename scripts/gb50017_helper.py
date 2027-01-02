#!/usr/bin/env python3
"""gb50017_helper.py — Offline GB 50017-2017 buckling & steel design-note checker.

Data provenance:
  - Appendix D Tables D.0.1~D.0.4 (953 verified cells) and Table D.0.5 alpha1~alpha3
    are distilled from yuluo554/steel-design-checker (MIT License), where they passed
    triple-source verification (publisher vector PDF + mirror table + D.0.5 formula).
  - Clauses/tables that were only 'located' (not verified) in the upstream repo are
    explicitly documented as reference aids in references/gb50017-checker.md and are
    NEVER silently claimed as double-source verified.
"""

from __future__ import annotations

import json
import math
import re
from pathlib import Path
from typing import Any

DATA_PATH = Path(__file__).resolve().parent.parent / "data" / "gb50017_buckling.json"
STANDARD_REF = "GB 50017-2017"
_CACHE: dict[str, Any] | None = None


def _load_data() -> dict[str, Any]:
    global _CACHE
    if _CACHE is None:
        raw = json.loads(DATA_PATH.read_text(encoding="utf-8"))
        curve_map: dict[str, list[tuple[float, float]]] = {"a": [], "b": [], "c": [], "d": []}
        for row in raw["tables"]["T-buckling-curve"]["values"]:
            cls = row["axes"]["section_class"]
            curve_map[cls].append((float(row["x"]), float(row["outputs"]["phi"])))
        for cls in curve_map:
            curve_map[cls].sort(key=lambda pair: pair[0])

        alpha_map: dict[tuple[str, str], tuple[float, float, float]] = {}
        for row in raw["tables"]["T-buckling-alpha"]["values"]:
            cls = row["axes"]["section_class"]
            reg = row["axes"]["lambda_n_regime"]
            out = row["outputs"]
            alpha_map[(cls, reg)] = (float(out["alpha1"]), float(out["alpha2"]), float(out["alpha3"]))

        _CACHE = {"curve": curve_map, "alpha": alpha_map}
    return _CACHE


def epsilon_k(fy: float = 235.0) -> float:
    """Steel grade correction factor εk = sqrt(235 / fy)."""
    if fy <= 0:
        raise ValueError("fy must be > 0")
    return math.sqrt(235.0 / fy)


def lookup_phi(section_class: str, slenderness: float, fy: float = 235.0) -> float:
    """Linear interpolation on verified GB 50017-2017 Tables D.0.1~D.0.4 (refuses extrapolation)."""
    cls = section_class.lower().strip()
    data = _load_data()["curve"]
    if cls not in data:
        raise ValueError(f"Unknown section_class '{section_class}', expected a/b/c/d")
    if slenderness < 0:
        raise ValueError("slenderness must be >= 0")

    x = slenderness / epsilon_k(fy)
    pts = data[cls]
    if x < pts[0][0] or x > pts[-1][0]:
        raise ValueError(f"λ/εk={x:.3f} out of verified table range [{pts[0][0]}, {pts[-1][0]}] for class {cls}")

    for i in range(len(pts) - 1):
        x0, y0 = pts[i]
        x1, y1 = pts[i + 1]
        if x0 <= x <= x1:
            if x1 == x0:
                return y0
            return y0 + (y1 - y0) * (x - x0) / (x1 - x0)
    return pts[-1][1]


def formula_phi(section_class: str, slenderness: float, fy: float = 235.0, E: float = 206000.0) -> float:
    """GB 50017-2017 Table D.0.5 piecewise formula for axial compression stability factor φ."""
    cls = section_class.lower().strip()
    alpha_map = _load_data()["alpha"]
    if cls not in ("a", "b", "c", "d"):
        raise ValueError(f"Unknown section_class '{section_class}', expected a/b/c/d")
    if slenderness < 0 or fy <= 0 or E <= 0:
        raise ValueError("slenderness must be >= 0 and fy, E > 0")

    lambda_n = (slenderness / math.pi) * math.sqrt(fy / E)
    if cls in ("a", "b"):
        a1, a2, a3 = alpha_map[(cls, "any")]
    else:
        reg = "<=1.05" if lambda_n <= 1.05 else ">1.05"
        a1, a2, a3 = alpha_map[(cls, reg)]

    if lambda_n <= 0.215:
        return 1.0 - a1 * lambda_n * lambda_n

    ln2 = lambda_n * lambda_n
    A = a2 + a3 * lambda_n + ln2
    disc = max(0.0, A * A - 4.0 * ln2)
    return (A - math.sqrt(disc)) / (2.0 * ln2)


def cross_check_phi(section_class: str, slenderness: float, fy: float = 235.0, E: float = 206000.0, tol: float = 0.001) -> dict[str, Any]:
    """Compare Appendix D table interpolation against Table D.0.5 formula."""
    phi_tab = lookup_phi(section_class, slenderness, fy=fy)
    phi_frm = formula_phi(section_class, slenderness, fy=fy, E=E)
    diff = abs(phi_tab - phi_frm)
    return {
        "standard_ref": STANDARD_REF,
        "section_class": section_class.lower(),
        "slenderness": round(slenderness, 3),
        "lambda_over_eps_k": round(slenderness / epsilon_k(fy), 3),
        "phi_table": round(phi_tab, 5),
        "phi_formula": round(phi_frm, 5),
        "abs_diff": round(diff, 6),
        "within_verified_tol": diff <= tol,
    }


def check_axial_compression(
    N_kN: float,
    A_mm2: float,
    l0x_mm: float,
    l0y_mm: float,
    ix_mm: float,
    iy_mm: float,
    *,
    section_class: str = "b",
    fy: float = 235.0,
    f_MPa: float = 215.0,
    E: float = 206000.0,
    lambda_limit: float = 150.0,
) -> dict[str, Any]:
    """Check GB 50017-2017 Clause 7.2.1 overall buckling and slenderness ratio (use positive compression N_kN)."""
    N_comp = abs(float(N_kN))
    lam_x = l0x_mm / ix_mm
    lam_y = l0y_mm / iy_mm
    lam_max = max(lam_x, lam_y)
    ctrl_axis = "x" if lam_x >= lam_y else "y"
    phi_chk = cross_check_phi(section_class, lam_max, fy=fy, E=E)
    phi = phi_chk["phi_table"]
    stress_MPa = (N_comp * 1000.0) / (phi * A_mm2)
    util = stress_MPa / f_MPa
    return {
        "standard_ref": STANDARD_REF,
        "N_kN": round(N_comp, 3),
        "A_mm2": round(A_mm2, 2),
        "lambda_x": round(lam_x, 2),
        "lambda_y": round(lam_y, 2),
        "lambda_max": round(lam_max, 2),
        "controlling_axis": ctrl_axis,
        "lambda_limit": lambda_limit,
        "slenderness_ok": lam_max <= lambda_limit,
        "phi_check": phi_chk,
        "phi": phi,
        "sigma_MPa": round(stress_MPa, 2),
        "f_MPa": f_MPa,
        "utilization": round(util, 4),
        "stability_ok": util <= 1.0,
        "ok": (lam_max <= lambda_limit) and (util <= 1.0) and phi_chk["within_verified_tol"],
    }


# ---------------------------------------------------------------------------
# GB 50017-2017 Table 4.4.1 design strength f (N/mm^2) with thickness bins:
#   t <= 16 | 16 < t <= 40 | 40 < t <= 63 | 63 < t <= 80 | 80 < t <= 100 (mm)
# Q235 has three strength bands in Table 4.4.1 (<=16: 215, 16~40: 205, 40~100: 200).
# Q355 (and legacy Q345) has five bands (305 / 295 / 290 / 280 / 270).
# Quality grade suffixes A-E (e.g. Q235B, Q355B, Q345B) are stripped automatically.
# ---------------------------------------------------------------------------
_DESIGN_STRENGTH_TABLE: dict[str, dict[str, Any]] = {
    "Q235": {"fy_MPa": 235.0, "f_MPa": (215.0, 205.0, 200.0, 200.0, 200.0)},
    "Q355": {"fy_MPa": 355.0, "f_MPa": (305.0, 295.0, 290.0, 280.0, 270.0)},
}
_THICKNESS_BINS: tuple[tuple[float, str], ...] = (
    (16.0, "t≤16mm"),
    (40.0, "16<t≤40mm"),
    (63.0, "40<t≤63mm"),
    (80.0, "63<t≤80mm"),
    (100.0, "80<t≤100mm"),
)


def _normalize_steel_grade(steel_grade: str) -> tuple[str, str, str | None]:
    """Strip optional quality suffix [A-E] (e.g. Q235B -> Q235) and map Q345 -> Q355."""
    raw_grade = str(steel_grade or "").strip().upper()
    m = re.fullmatch(r"(Q\d{3})([A-E])?", raw_grade)
    if not m:
        return raw_grade, raw_grade, None
    base, quality = m.group(1), m.group(2)
    grade = "Q355" if base == "Q345" else base
    return raw_grade, grade, quality


def design_strength_gb50017(steel_grade: str, thickness_mm: float) -> dict[str, Any]:
    """Return GB 50017-2017 Table 4.4.1 design strength f for a steel grade and plate thickness.

    Accepts grades with or without quality suffixes A-E (e.g. Q235, Q235B, Q355B, Q345B).
    Invalid grades, non-positive thickness, thickness > 100 mm and non-finite inputs
    return ``ok: False`` with an explanatory ``error`` instead of extrapolating.
    """
    raw_grade, grade, quality = _normalize_steel_grade(steel_grade)
    try:
        t = float(thickness_mm)
    except (TypeError, ValueError):
        return {
            "ok": False,
            "standard_ref": STANDARD_REF,
            "grade": raw_grade,
            "thickness_mm": thickness_mm,
            "error": "thickness_mm must be numeric",
        }
    if grade not in _DESIGN_STRENGTH_TABLE:
        return {
            "ok": False,
            "standard_ref": STANDARD_REF,
            "grade": raw_grade,
            "thickness_mm": t,
            "error": f"unsupported steel grade '{steel_grade}' (verified: Q235[A-E], Q355[A-E]/Q345[A-E])",
        }
    if not math.isfinite(t) or t <= 0.0 or t > 100.0:
        return {
            "ok": False,
            "standard_ref": STANDARD_REF,
            "grade": grade,
            "thickness_mm": t,
            "error": "thickness_mm must satisfy 0 < t <= 100 mm for Table 4.4.1",
        }
    row = _DESIGN_STRENGTH_TABLE[grade]
    for idx, (upper, label) in enumerate(_THICKNESS_BINS):
        if t <= upper + 1e-9:
            f_val = float(row["f_MPa"][idx])
            eff_label = "40<t≤100mm" if (grade == "Q235" and t > 40.0 + 1e-9) else label
            return {
                "ok": True,
                "standard_ref": STANDARD_REF,
                "grade": grade,
                "input_grade": raw_grade,
                "quality_grade": quality,
                "thickness_mm": t,
                "thickness_bin": eff_label,
                "f_MPa": f_val,
                "fy_MPa": float(row["fy_MPa"]),
                "source": "GB 50017-2017 表4.4.1（已核实牌号 Q235、Q355/Q345）",
                "note": "设计强度按板厚分档取值；超过 100 mm 或未核实牌号不做外推。",
            }
    return {
        "ok": False,
        "standard_ref": STANDARD_REF,
        "grade": grade,
        "thickness_mm": t,
        "error": "thickness out of table range",
    }


def check_axial_force(
    N_kN: float,
    A_mm2: float,
    l0x_mm: float,
    l0y_mm: float,
    ix_mm: float,
    iy_mm: float,
    *,
    steel: str = "Q235",
    thickness_mm: float = 10.0,
    section_class: str = "b",
    fy_MPa: float | None = None,
    f_MPa: float | None = None,
    E: float = 206000.0,
    lambda_limit: float = 150.0,
    tension_lambda_limit: float | None = 350.0,
) -> dict[str, Any]:
    """Sign-aware axial force check: N>0 tension (strength + [λ]), N<0 compression (buckling).

    Tension is governed by gross-section tensile strength sigma = N/A <= f and tension
    slenderness ratio lambda_max <= tension_lambda_limit (GB 50017-2017 Table 7.4.7,
    default 350; pass 250/300 for truss/crane dynamic load cases, or None to skip).
    Tension never invokes the compression buckling coefficient phi. Compression delegates
    to :func:`check_axial_compression` with the thickness-reduced design strength from
    GB 50017-2017 Table 4.4.1 unless ``f_MPa`` is supplied explicitly.
    """
    try:
        N = float(N_kN)
        A = float(A_mm2)
        l0x, l0y, ix, iy = float(l0x_mm), float(l0y_mm), float(ix_mm), float(iy_mm)
    except (TypeError, ValueError):
        return {
            "ok": False,
            "standard_ref": STANDARD_REF,
            "mode": "invalid",
            "error": "axial force and section inputs must be numeric",
        }
    if not all(math.isfinite(v) for v in (N, A, l0x, l0y, ix, iy)):
        return {
            "ok": False,
            "standard_ref": STANDARD_REF,
            "mode": "invalid",
            "error": "axial force and section inputs must be finite",
        }
    if A <= 0.0 or ix <= 0.0 or iy <= 0.0 or l0x <= 0.0 or l0y <= 0.0:
        return {
            "ok": False,
            "standard_ref": STANDARD_REF,
            "mode": "invalid",
            "error": "A_mm2, ix_mm, iy_mm, l0x_mm and l0y_mm must all be > 0",
        }

    strength = design_strength_gb50017(steel, thickness_mm)
    if not strength["ok"]:
        return {
            "ok": False,
            "standard_ref": STANDARD_REF,
            "mode": "invalid",
            "error": strength.get("error", "invalid steel/thickness"),
            "design_strength": strength,
        }
    grade = strength["grade"]
    fy_val = float(strength["fy_MPa"]) if fy_MPa is None else float(fy_MPa)
    f_val = float(strength["f_MPa"]) if f_MPa is None else float(f_MPa)
    if not (math.isfinite(fy_val) and fy_val > 0.0 and math.isfinite(f_val) and f_val > 0.0):
        return {
            "ok": False,
            "standard_ref": STANDARD_REF,
            "mode": "invalid",
            "error": "fy_MPa and f_MPa must be > 0",
        }

    if N == 0.0:
        return {
            "ok": True,
            "standard_ref": STANDARD_REF,
            "mode": "zero",
            "N_kN": 0.0,
            "abs_N_kN": 0.0,
            "A_mm2": round(A, 2),
            "steel": grade,
            "thickness_mm": float(thickness_mm),
            "f_MPa": f_val,
            "fy_MPa": fy_val,
            "sigma_MPa": 0.0,
            "utilization": 0.0,
            "phi": None,
            "strength_ok": True,
            "stability_ok": None,
            "slenderness_ok": None,
            "design_strength": strength,
            "note": "轴力为 0，强度利用率 0；未进行稳定验算。",
        }

    if N > 0.0:
        stress = (N * 1000.0) / A
        util = stress / f_val
        lam_x = l0x / ix
        lam_y = l0y / iy
        lam_max = max(lam_x, lam_y)
        ctrl_axis = "x" if lam_x >= lam_y else "y"
        if tension_lambda_limit is not None:
            t_lim = float(tension_lambda_limit)
            if not math.isfinite(t_lim) or t_lim <= 0.0:
                return {
                    "ok": False,
                    "standard_ref": STANDARD_REF,
                    "mode": "invalid",
                    "error": "tension_lambda_limit must be > 0 when provided",
                }
            slenderness_ok: bool | None = lam_max <= t_lim
        else:
            t_lim = None
            slenderness_ok = None
        strength_ok = util <= 1.0
        return {
            "ok": strength_ok and (slenderness_ok is not False),
            "standard_ref": STANDARD_REF,
            "mode": "tension",
            "N_kN": round(N, 3),
            "abs_N_kN": round(N, 3),
            "A_mm2": round(A, 2),
            "steel": grade,
            "thickness_mm": float(thickness_mm),
            "f_MPa": f_val,
            "fy_MPa": fy_val,
            "lambda_x": round(lam_x, 2),
            "lambda_y": round(lam_y, 2),
            "lambda_max": round(lam_max, 2),
            "controlling_axis": ctrl_axis,
            "tension_lambda_limit": t_lim,
            "sigma_MPa": round(stress, 2),
            "utilization": round(util, 4),
            "phi": None,
            "strength_ok": strength_ok,
            "stability_ok": None,
            "slenderness_ok": slenderness_ok,
            "design_strength": strength,
            "standard": "GB 50017-2017 7.1.1 / 表7.4.7",
            "note": "N>0 受拉：按毛截面强度 σ=N/A≤f 与受拉长细比 λ≤[λ] 控制，不调用整体稳定系数 φ。",
        }

    # N < 0: compression. Reuse the verified buckling helper with |N|.
    res = check_axial_compression(
        abs(N), A, l0x, l0y, ix, iy,
        section_class=section_class, fy=fy_val, f_MPa=f_val, E=E, lambda_limit=lambda_limit,
    )
    res["standard_ref"] = STANDARD_REF
    res["mode"] = "compression"
    res["N_kN"] = round(N, 3)
    res["abs_N_kN"] = round(abs(N), 3)
    res["steel"] = grade
    res["thickness_mm"] = float(thickness_mm)
    res["fy_MPa"] = fy_val
    res["phi"] = res["phi_check"]["phi_table"]
    res["strength_ok"] = res["sigma_MPa"] <= f_val
    res["design_strength"] = strength
    res["standard"] = "GB 50017-2017 7.2.1（整体稳定）+ 表4.4.1（厚度折减设计强度）"
    res["note"] = "N<0 受压：按 |N| 调用已验证的整体稳定验算，设计强度 f 按板厚分档折减。"
    return res


def audit_steel_design_notes(text: str) -> list[dict[str, str]]:
    """Audit Chinese steel design description text against 8 distilled GB 50017 / GB 55006 / JGJ 82 rules."""
    findings: list[dict[str, str]] = []

    def add(rule_id: str, status: str, clause: str, message: str) -> None:
        findings.append({"rule_id": rule_id, "status": status, "clause": clause, "message": message})

    # 1. Steel grade annotation & consistency
    grades = sorted(set(re.findall(r"\bQ(?:235|345|355|390|420|460)(?:[A-E])?\b", text)))
    if not grades:
        add("R-STEEL-GRADE-ANNOTATION", "warning", "GB 50017-2017:4.3.2", "未检测到钢材牌号与质量等级标注（如 Q235B / Q355B）。")
    else:
        missing_q = [g for g in grades if not re.search(r"[A-E]$", g)]
        if missing_q:
            add("R-STEEL-GRADE-ANNOTATION", "warning", "GB 50017-2017:4.3.2", f"牌号 {missing_q} 缺少质量等级字母（A/B/C/D/E）。")
        else:
            add("R-STEEL-GRADE-ANNOTATION", "pass", "GB 50017-2017:4.3.2", f"已标注钢材牌号与质量等级：{', '.join(grades)}。")
    if len(set(re.findall(r"Q\d{3}", text))) > 1:
        add("R-STEEL-GRADE-CONSISTENCY", "info", "GB 50017-2017:4.3.2", "存在多个钢材牌号系列，请确认主体与连接板/加劲肋适用范围已分别注明。")

    # 2. Weld quality class
    if any(k in text for k in ("对接焊缝", "焊缝质量", "焊缝等级")):
        if any(k in text for k in ("一级", "二级", "三级")):
            add("R-WELD-CLASS-001", "pass", "GB 50017-2017:11.1.6 / GB 55006-2021:7.2.3", "已标注焊缝质量等级。")
        else:
            add("R-WELD-CLASS-001", "warning", "GB 50017-2017:11.1.6 / GB 55006-2021:7.2.3", "提及对接焊缝但未注明一/二/三级质量等级。")

    # 3. Fillet weld leg & electrode matching
    if any(k in text for k in ("角焊缝", "焊脚", "hf")):
        if re.search(r"E43|E50|E55", text):
            add("R-WELD-ELECTRODE", "pass", "GB 50017-2017:4.3.6", "已注明焊条型号。")
        else:
            add("R-WELD-ELECTRODE", "warning", "GB 50017-2017:4.3.6", "提及角焊缝但未注明匹配焊条型号（如 Q235 用 E43 系列）。")

    # 4. High-strength bolt slip factor & surface treatment
    if any(k in text for k in ("高强螺栓", "高强度螺栓", "摩擦型")):
        if any(k in text for k in ("抗滑移", "μ", "mu", "喷砂", "喷丸", "钢丝刷")):
            add("R-SLIP-SURFACE-MU", "pass", "JGJ 82-2011:6.2.6 / GB 50017-2017:11.4.2", "已说明摩擦面处理或抗滑移系数。")
        else:
            add("R-SLIP-SURFACE-MU", "warning", "JGJ 82-2011:6.2.6 / GB 50017-2017:11.4.2", "提及高强螺栓/摩擦型连接但缺少摩擦面处理方式及抗滑移系数 μ。")

    # 5. Fire & anti-corrosion coating
    if any(k in text for k in ("防腐", "除锈", "涂装", "油漆", "底漆")):
        if re.search(r"Sa\s*2\.?5|St\s*2|干膜|μm|um|漆", text, flags=re.IGNORECASE):
            add("R-FIRE-COATING", "pass", "GB 55006-2021:6.3.3", "已标注除锈等级或防腐涂装要求。")
        else:
            add("R-FIRE-COATING", "warning", "GB 55006-2021:6.3.3", "建议补全除锈等级（如 Sa2.5）、涂层体系及干膜厚度。")
    else:
        add("R-FIRE-COATING", "warning", "GB 55006-2021:6.3.3", "设计说明中未见防腐/除锈涂装要求。")

    # 6. High temp > 100°C
    if any(k in text for k in ("100℃", "100°C", "高温")):
        if any(k in text for k in ("温度作用", "隔热", "防护", "耐热")):
            add("R-HIGH-TEMP-PROTECTION", "pass", "GB 50017-2017:18.3.3", "已针对高温环境注明温度作用或防护措施。")
        else:
            add("R-HIGH-TEMP-PROTECTION", "warning", "GB 50017-2017:18.3.3", "提及高温环境但未注明温度作用验算与防护措施。")

    return findings


if __name__ == "__main__":
    print("=== Self-test: GB 50017-2017 Appendix D ===")
    for cls, lam in [("a", 60), ("b", 80), ("b", 120), ("c", 100), ("d", 140)]:
        r = cross_check_phi(cls, lam, fy=235.0)
        print(f"  class={cls} λ={lam}: tab={r['phi_table']:.4f}, frm={r['phi_formula']:.4f}, diff={r['abs_diff']:.6f}, ok={r['within_verified_tol']}")
    chk = check_axial_compression(150.0, 2248.0, 3000.0, 3000.0, 23.0, 38.0, section_class="b", fy=235.0, f_MPa=215.0)
    print("  axial check:", json.dumps(chk, ensure_ascii=False))
