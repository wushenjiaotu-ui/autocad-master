"""Deterministic helper invariants: angle sections, double angles, 953-cell buckling table, welds, RC beams."""
from __future__ import annotations

import json
import math

import pytest

from gb50010_helper import (
    design_rect_beam_flexure,
    design_rect_beam_shear,
    design_t_beam_flexure,
    effective_depth_h0,
)
from gb50017_helper import DATA_PATH, check_axial_compression, cross_check_phi, lookup_phi
from steel_section_helper import compute_angle, lookup_gbt706_angle, make_double_angle
from steel_truss_helper import ANGLE_WELD_SPLIT, design_angle_fillet_weld


class TestAngleSection:
    def test_rounded_table_area_exceeds_net_rectangle(self):
        a = compute_angle(75, 75, 6, 8.0, name="L75x6")
        net_rect = 2 * 75 * 6 - 6 * 6
        assert net_rect == 864.0
        assert a.area_mm2 == pytest.approx(876.02, abs=0.05)
        assert a.area_mm2 > net_rect
        assert a.mass_kg_m == pytest.approx(a.area_mm2 * 1e-6 * 7850, abs=0.002)
        assert a.r_root_mm == 8.0 and a.r_toe_mm == pytest.approx(2.0)

    def test_lookup_is_case_and_separator_tolerant(self):
        table = lookup_gbt706_angle("L75x6")
        computed = compute_angle(75, 75, 6, table.r_root_mm, name=table.name)
        assert table.area_mm2 == pytest.approx(computed.area_mm2, abs=0.02)
        assert table.Iy_mm4 == pytest.approx(computed.Iy_mm4, abs=0.2)
        assert lookup_gbt706_angle("l75×6").area_mm2 == pytest.approx(table.area_mm2, abs=0.02)
        assert lookup_gbt706_angle("L100X8").h_mm == 100.0
        with pytest.raises(KeyError):
            lookup_gbt706_angle("L999x99")

    def test_double_equal_angle_parallel_axis(self):
        a = compute_angle(75, 75, 6, 8.0, name="L75x6")
        d = make_double_angle(a, gusset_gap_mm=10.0)
        assert d.arrangement == "back_to_back_equal"
        assert d.area_mm2 == pytest.approx(2 * a.area_mm2, abs=0.02)
        assert d.mass_kg_m == pytest.approx(2 * a.mass_kg_m, abs=0.004)
        assert d.Ix_mm4 == pytest.approx(2 * a.Iy_mm4, abs=0.3)
        expected_iy = 2 * (a.Iz_mm4 + a.area_mm2 * (a.ys_mm + 10.0 / 2.0) ** 2)
        assert d.Iy_mm4 == pytest.approx(expected_iy, rel=1e-4)
        assert d.ix_mm == pytest.approx(a.iy_mm, abs=0.002)
        assert d.iy_mm > a.iz_mm
        assert d.z0_mm == pytest.approx(a.ys_mm, abs=0.002)

    def test_double_unequal_angle_auto_arrangement(self):
        a = lookup_gbt706_angle("L125x80x8")
        d = make_double_angle(a, gusset_gap_mm=12.0, arrangement="auto")
        assert d.arrangement == "short_legs_back_to_back"
        assert d.area_mm2 == pytest.approx(2 * a.area_mm2, abs=0.03)
        d0 = make_double_angle(a, gusset_gap_mm=0.0, arrangement="short_legs_back_to_back")
        assert d.Iy_mm4 > d0.Iy_mm4


class TestBucklingTable:
    def test_table_has_953_cells_and_is_complete_monotone(self):
        data = json.loads(DATA_PATH.read_text(encoding="utf-8"))
        rows = data["tables"]["T-buckling-curve"]["values"]
        assert len(rows) == 953
        by_class: dict[str, list[tuple[float, float]]] = {}
        for r in rows:
            cls = r["axes"]["section_class"]
            by_class.setdefault(cls, []).append((float(r["x"]), float(r["outputs"]["phi"])))
        assert set(by_class) == {"a", "b", "c", "d"}
        for cls, pairs in by_class.items():
            xs = [p[0] for p in pairs]
            assert xs == sorted(xs)
            assert len(xs) == len(set(xs))
            assert xs == list(range(0, int(max(xs)) + 1)), f"{cls} has holes"
            phis = [p[1] for p in pairs]
            assert all(0.0 < phis[i] <= 1.0 for i in range(len(phis)))
            assert all(phis[i + 1] <= phis[i] + 1e-12 for i in range(len(phis) - 1))

    def test_table_vs_formula_cross_check(self):
        for cls in ("a", "b", "c", "d"):
            for lam in (30.0, 80.0, 120.0, 150.0):
                cc = cross_check_phi(cls, lam, fy=235.0)
                assert cc["within_verified_tol"] is True, (cls, lam, cc)
                assert abs(cc["phi_table"] - cc["phi_formula"]) <= 0.001
        assert lookup_phi("b", 130.435, fy=235.0) == pytest.approx(0.38526, abs=1e-5)
        with pytest.raises(ValueError):
            lookup_phi("b", 251.0)

    def test_interpolation_endpoints_continuity_and_no_extrapolation(self):
        data = json.loads(DATA_PATH.read_text(encoding="utf-8"))
        rows = data["tables"]["T-buckling-curve"]["values"]
        by_class: dict[str, list[tuple[float, float]]] = {}
        for r in rows:
            cls = r["axes"]["section_class"]
            x, phi = float(r["x"]), float(r["outputs"]["phi"])
            assert math.isfinite(x) and math.isfinite(phi), r
            assert 0.0 < phi <= 1.0, r
            by_class.setdefault(cls, []).append((x, phi))
        eps = 1e-7
        for cls, pairs in by_class.items():
            pairs.sort()
            for i, (x, phi) in enumerate(pairs):
                at_node = lookup_phi(cls, x, fy=235.0)
                assert math.isfinite(at_node)
                assert at_node == pytest.approx(phi, abs=1e-6), (cls, x, at_node, phi)
                if i + 1 < len(pairs):
                    x_next, phi_next = pairs[i + 1]
                    assert x_next - x == pytest.approx(1.0)
                    left = lookup_phi(cls, x + eps, fy=235.0)
                    right = lookup_phi(cls, x_next - eps, fy=235.0)
                    slope = phi_next - phi
                    assert left == pytest.approx(phi + slope * eps, abs=2e-6), (cls, x)
                    assert right == pytest.approx(phi + slope * (1.0 - eps), abs=2e-6), (cls, x_next)
                    assert abs(left - phi) < 1e-4 and abs(right - phi_next) < 1e-4
            max_x = pairs[-1][0]
            with pytest.raises(ValueError):
                lookup_phi(cls, max_x + 0.5, fy=235.0)
            with pytest.raises(ValueError):
                lookup_phi(cls, -0.1, fy=235.0)

    def test_axial_compression_pass_and_fail(self):
        ok_res = check_axial_compression(140, 1760, 3000, 3000, 23.0, 23.0, section_class="b")
        assert ok_res["lambda_max"] == pytest.approx(130.435, abs=0.01)
        assert ok_res["phi_check"]["phi_table"] == pytest.approx(0.38526, abs=1e-4)
        assert ok_res["sigma_MPa"] == pytest.approx(206.45, abs=0.1)
        assert ok_res["ok"] is True and ok_res["stability_ok"] is True
        assert ok_res["standard_ref"] == "GB 50017-2017"
        fail_res = check_axial_compression(300, 1760, 3000, 3000, 23.0, 23.0, section_class="b")
        assert fail_res["ok"] is False and fail_res["sigma_MPa"] == pytest.approx(442.44, abs=0.1)
        slender = check_axial_compression(50, 1760, 2000, 2000, 10.0, 10.0, section_class="b")
        assert slender["slenderness_ok"] is False and slender["ok"] is False


class TestAngleFilletWeld:
    def test_l75x6_300kn_split_and_rounding(self):
        w = design_angle_fillet_weld(300, "L75x6", 8)
        assert w["ok"] is True
        assert w["standard_ref"] == "GB 50017-2017"
        coeff = ANGLE_WELD_SPLIT["back_to_back_equal"]
        assert coeff == (0.70, 0.30)
        assert sum(w["split_coeff"].values()) == pytest.approx(1.0)
        assert w["heel"]["N_kN"] == pytest.approx(210.0)
        assert w["toe"]["N_kN"] == pytest.approx(90.0)
        assert w["hf_bounds_mm"]["min"] == 5
        assert w["heel"]["hf_mm"] == 6.0 and w["toe"]["hf_mm"] == 6.0
        assert w["heel"]["lw_calc_mm"] == pytest.approx(210000 / (2 * 0.7 * 6 * 160), abs=0.1)
        assert w["toe"]["lw_calc_mm"] == pytest.approx(90000 / (2 * 0.7 * 6 * 160), abs=0.1)
        assert w["heel"]["lw_act_mm"] == 170.0
        assert w["toe"]["lw_act_mm"] == 80.0
        for leg in ("heel", "toe"):
            assert w[leg]["lw_act_mm"] % 5 == 0
            assert w[leg]["lw_act_mm"] >= w[leg]["lw_calc_mm"] + 2 * w[leg]["hf_mm"] - 1e-9
            assert w[leg]["lw_act_mm"] >= 40
            assert w[leg]["len_ok"] is True

    def test_invalid_thickness_is_rejected(self):
        with pytest.raises(ValueError):
            design_angle_fillet_weld(300, "L75x6", 0.0)


class TestConcreteBeam:
    def test_simple_supported_beam_flexure(self):
        r = design_rect_beam_flexure(90.0, 250.0, 500.0, "C30", "HRB400", a_s_mm=40.0)
        assert r["ok"] is True
        assert r["standard_ref"] == "GB 50010-2010(2015)"
        assert r["h0_mm"] == pytest.approx(460.0)
        alpha_s = 90e6 / (1.0 * 14.3 * 250 * 460 ** 2)
        xi = 1 - math.sqrt(1 - 2 * alpha_s)
        as_calc = 90e6 / (360.0 * (1 - 0.5 * xi) * 460.0)
        assert r["alpha_s"] == pytest.approx(alpha_s, abs=0.001)
        assert r["xi"] == pytest.approx(xi, abs=0.001)
        assert r["As_calc_mm2"] == pytest.approx(as_calc, abs=0.3)
        assert r["As_req_mm2"] == pytest.approx(max(as_calc, r["As_min_mm2"]), abs=0.3)
        assert r["recommended_rebar"]["As_pro_mm2"] >= r["As_req_mm2"]
        assert effective_depth_h0(500, 40) == 460.0
        assert effective_depth_h0(500, 40, top_crossing_drop_mm=25) == 435.0

    def test_beam_shear_with_stirrups(self):
        r = design_rect_beam_shear(60.0, 250.0, 500.0, "C30", "HPB300", a_s_mm=40.0, stirrup_d_mm=8, s_mm=150)
        assert r["ok"] is True
        assert r["standard_ref"] == "GB 50010-2010(2015)"
        assert r["Vc_kN"] == pytest.approx(0.7 * 1.43 * 250 * 460 / 1000, abs=0.05)
        assert r["Vsv_kN"] == pytest.approx(270 * (2 * math.pi * 8 ** 2 / 4) / 150 * 460 / 1000, abs=0.2)
        assert r["Vu_kN"] == pytest.approx(r["Vc_kN"] + r["Vsv_kN"], abs=0.05)
        assert r["strength_ok"] is True and r["rho_sv_ok"] is True and r["s_ok"] is True
        fail = design_rect_beam_shear(2000.0, 250.0, 500.0, "C30", "HPB300", a_s_mm=40.0)
        assert fail["ok"] is False and fail["section_ok"] is False

    def test_t_beam_type_selection(self):
        tf = design_t_beam_flexure(200.0, 250.0, 800.0, 800.0, 100.0, "C30", "HRB400", a_s_mm=50.0)
        assert tf["ok"] is True and tf["t_type"] == "Type-I"
        assert tf["standard_ref"] == "GB 50010-2010(2015)"
        assert tf["As_calc_mm2"] > 0 and tf["As_req_mm2"] >= tf["As_calc_mm2"]
        t2 = design_t_beam_flexure(900.0, 250.0, 800.0, 800.0, 100.0, "C30", "HRB400", a_s_mm=50.0)
        assert t2.get("t_type") == "Type-II"
        assert t2.get("As_calc_mm2", 0) > tf["As_calc_mm2"]
