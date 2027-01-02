"""GB 50017-2017 steel thickness strength reduction, grade suffix parsing, and tension/compression checks."""
from __future__ import annotations

import pytest


class TestDesignStrengthThickness:
    def test_q235_thickness_bins_gb50017_table_4_4_1(self):
        from gb50017_helper import design_strength_gb50017

        # GB 50017-2017 Table 4.4.1: Q235 is 215 (<=16), 205 (>16..40), 200 (>40..100).
        expected = [
            (6.0, 215), (16.0, 215), (16.1, 205), (30.0, 205), (40.0, 205),
            (41.0, 200), (63.0, 200), (64.0, 200), (80.0, 200), (81.0, 200), (100.0, 200),
        ]
        for t, f in expected:
            r = design_strength_gb50017("Q235", t)
            assert r["ok"] is True, (t, r)
            assert r["f_MPa"] == f, (t, r)
            assert r["grade"] == "Q235"
            assert r["standard_ref"] == "GB 50017-2017"

    def test_q355_and_quality_grade_suffixes(self):
        from gb50017_helper import design_strength_gb50017

        assert design_strength_gb50017("Q355", 16.0)["f_MPa"] == 305
        assert design_strength_gb50017("Q355", 20.0)["f_MPa"] == 295
        assert design_strength_gb50017("Q355", 50.0)["f_MPa"] == 290
        assert design_strength_gb50017("Q355", 70.0)["f_MPa"] == 280
        assert design_strength_gb50017("Q355", 90.0)["f_MPa"] == 270
        # Quality suffixes [A-E] and legacy Q345 alias are accepted.
        assert design_strength_gb50017("Q235B", 12.0)["f_MPa"] == 215
        assert design_strength_gb50017("Q235B", 65.0)["f_MPa"] == 200
        assert design_strength_gb50017("Q355B", 16.0)["f_MPa"] == 305
        assert design_strength_gb50017("Q345D", 12.0)["f_MPa"] == 305
        assert design_strength_gb50017("Q235", 8.0)["f_MPa"] > design_strength_gb50017("Q235", 20.0)["f_MPa"]

    def test_invalid_grade_and_thickness_rejected(self):
        from gb50017_helper import design_strength_gb50017

        assert design_strength_gb50017("Q999", 10.0)["ok"] is False
        assert design_strength_gb50017("Q235Z", 10.0)["ok"] is False
        assert design_strength_gb50017("Q235", 0.0)["ok"] is False
        assert design_strength_gb50017("Q235", 101.0)["ok"] is False
        assert design_strength_gb50017("Q235", -5.0)["ok"] is False


class TestAxialSignSwitch:
    def test_tension_uses_strength_and_slenderness_gate(self):
        from gb50017_helper import check_axial_force

        r = check_axial_force(140.0, 1760.0, 3000.0, 3000.0, 23.0, 23.0, section_class="b", thickness_mm=10.0)
        assert r["ok"] is True
        assert r["mode"] == "tension"
        assert r["f_MPa"] == 215
        assert r["sigma_MPa"] == pytest.approx(140000 / 1760, abs=0.05)
        assert r["utilization"] == pytest.approx(79.545 / 215, abs=0.002)
        assert r["stability_ok"] is None and r["strength_ok"] is True
        assert r["slenderness_ok"] is True
        assert r["standard_ref"] == "GB 50017-2017"

        # Exceeding tension slenderness limit (e.g. truss tie limit 250 / default 350) must fail.
        slender = check_axial_force(
            50.0, 1760.0, 6000.0, 6000.0, 15.0, 15.0,
            section_class="b", thickness_mm=10.0, tension_lambda_limit=350.0,
        )
        assert slender["mode"] == "tension"
        assert slender["strength_ok"] is True
        assert slender["slenderness_ok"] is False
        assert slender["ok"] is False

    def test_tension_over_strength_fails(self):
        from gb50017_helper import check_axial_force

        r = check_axial_force(400.0, 1760.0, 3000.0, 3000.0, 23.0, 23.0, section_class="b", thickness_mm=10.0)
        assert r["ok"] is False and r["mode"] == "tension" and r["strength_ok"] is False

    def test_negative_force_is_compression_and_sign_changes_utilisation(self):
        from gb50017_helper import check_axial_compression, check_axial_force

        compression = check_axial_force(-140.0, 1760.0, 3000.0, 3000.0, 23.0, 23.0, section_class="b", thickness_mm=10.0)
        tension = check_axial_force(+140.0, 1760.0, 3000.0, 3000.0, 23.0, 23.0, section_class="b", thickness_mm=10.0)
        legacy = check_axial_compression(140.0, 1760.0, 3000.0, 3000.0, 23.0, 23.0, section_class="b")
        assert compression["ok"] is True and compression["mode"] == "compression"
        assert compression["sigma_MPa"] == pytest.approx(legacy["sigma_MPa"], abs=1e-9)
        assert compression["phi"] == pytest.approx(legacy["phi"], abs=1e-9)
        assert compression["utilization"] == pytest.approx(legacy["utilization"], abs=1e-9)
        assert compression["utilization"] == pytest.approx(tension["utilization"] / 0.38526, rel=0.01)
        assert compression["utilization"] > 2 * tension["utilization"]

    def test_thickness_reduction_applies_to_axial_force(self):
        from gb50017_helper import check_axial_force

        thin = check_axial_force(200.0, 5000.0, 3000.0, 3000.0, 80.0, 80.0, section_class="b", thickness_mm=12.0)
        thick = check_axial_force(200.0, 5000.0, 3000.0, 3000.0, 80.0, 80.0, section_class="b", thickness_mm=20.0)
        assert thin["f_MPa"] == 215 and thick["f_MPa"] == 205
        assert thick["utilization"] > thin["utilization"]
        assert thin["ok"] is True and thick["ok"] is True

    def test_zero_force_and_invalid_inputs(self):
        from gb50017_helper import check_axial_force

        z = check_axial_force(0.0, 1760.0, 3000.0, 3000.0, 23.0, 23.0)
        assert z["ok"] is True and z["mode"] == "zero" and z["utilization"] == 0.0
        bad = check_axial_force(100.0, 0.0, 3000.0, 3000.0, 23.0, 23.0)
        assert bad["ok"] is False
