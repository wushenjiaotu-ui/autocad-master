"""v4.1 deep DXF audit gates, 10 steel truss constructive assertions, and GB 50010 bent-bar segment sync."""
from __future__ import annotations

from pathlib import Path

import ezdxf


class TestDxfDeepAuditGates:
    def test_insert_recursion_and_broken_dimension_blocks_gate(self, tmp_path: Path):
        from cad_bridge import inspect_drawing
        from cad_layout_helper import ensure_dimension_geometry

        comp = ezdxf.new("R2018")
        blk = comp.blocks.new("PANEL_A")
        blk.add_line((0, 0), (100, 0), dxfattribs={"layer": "结构轮廓_粗"})
        blk.add_text("拼接板 -10×200×400", height=3.5, dxfattribs={"insert": (10, 20)})
        dim = blk.add_linear_dim(base=(50, 15), p1=(0, 0), p2=(100, 0))
        dim.render()
        old_gname = dim.dimension.dxf.geometry
        dim.dimension.dxf.geometry = "*D999"
        if old_gname in comp.blocks:
            comp.blocks.delete_block(old_gname, safe=False)
        comp.modelspace().add_blockref("PANEL_A", (20, 30))

        broken_p = tmp_path / "broken_dim.dxf"
        comp.saveas(broken_p)
        r_bad = inspect_drawing(broken_p)
        assert r_bad["checked_scope"]["expanded_insert_blocks"] == 1
        assert r_bad["quality_gates"]["broken_dimension_blocks"] == 1
        assert r_bad["quality_gates"]["all_clean"] is False
        assert r_bad["structure_clean"] is False
        assert r_bad["audit_grade"] == "FAIL"

        ensure_dimension_geometry(comp)
        fixed_p = tmp_path / "fixed_dim.dxf"
        comp.saveas(fixed_p)
        r_ok = inspect_drawing(fixed_p)
        assert r_ok["quality_gates"]["broken_dimension_blocks"] == 0

    def test_dimension_text_collision_out_of_frame_fonts_hatch_penetration_and_lint(self, tmp_path: Path):
        from cad_bridge import create_gb_doc, inspect_drawing

        doc, _ = create_gb_doc(sheet="A3L", std="struct", title="测试钢屋架节点", dwg_no="S-01")
        doc.styles.new("BAD_LINUX", dxfattribs={"font": "LiberationMono-Regular.ttf"})
        msp = doc.modelspace()

        # (1) Long CJK note protruding right inner border (x1=415) -> text_out_of_frame
        msp.add_text(
            "注：本钢屋架下弦拼接节点板采用双面角焊缝且须满焊处理",
            height=4.0,
            dxfattribs={"layer": "文字说明", "style": "GB_TEXT", "insert": (340, 200)},
        )
        # (2) Concrete HATCH + penetrating steel line + text inside hatch
        hatch = msp.add_hatch(dxfattribs={"layer": "混凝土柱填充"})
        hatch.paths.add_polyline_path([(60, 60), (140, 60), (140, 120), (60, 120)], is_closed=True)
        msp.add_line((50, 90), (150, 90), dxfattribs={"layer": "钢构件"})
        msp.add_text("说明文字", height=3.5, dxfattribs={"layer": "文字说明", "style": "GB_TEXT", "insert": (85, 88)})

        # (3) Native DIMENSION whose measurement text is crossed by a structural line
        dim = msp.add_linear_dim(base=(220, 175), p1=(180, 160), p2=(260, 160), dimstyle="GB_DIM")
        dim.render()
        msp.add_line((220, 165), (220, 190), dxfattribs={"layer": "结构轮廓_粗"})

        # (4) Engineering lint: filename leak, code eq, process word, duplicate legend symbol
        msp.add_text("详见 spec_v3.json 与 hf=8 二轮返工记录", height=3.5,
                     dxfattribs={"layer": "文字说明", "style": "GB_TEXT", "insert": (40, 230)})
        msp.add_circle((40, 210), 1.5, dxfattribs={"layer": "图例"})
        msp.add_text("● 支座中心", height=3.5,
                     dxfattribs={"layer": "文字说明", "style": "GB_TEXT", "insert": (45, 208.5)})

        p = tmp_path / "deep_issues.dxf"
        doc.saveas(p)
        r = inspect_drawing(p)
        qg = r["quality_gates"]
        assert qg["text_out_of_frame"] >= 1
        assert qg["non_windows_fonts"] >= 1
        assert qg["text_hatch_collisions"] >= 1
        assert qg["steel_concrete_penetrations"] >= 1
        assert qg["dimension_text_collisions"] >= 1
        assert qg["all_clean"] is False
        assert r["audit_grade"] == "FAIL"
        lint_items = r.get("issues", {}).get("engineering_lint", [])
        lint_types = {it.get("rule") or it.get("type") for it in lint_items}
        assert {"filename_leak", "code_identifier", "iteration_or_draft_word", "duplicate_legend_symbol"}.issubset(lint_types), lint_items
        assert any("hf=8" in str(it.get("matched", "")) for it in lint_items), lint_items

    def test_scale_aware_member_clearance_and_full_pass_grade(self, tmp_path: Path):
        from cad_bridge import create_gb_doc, inspect_drawing

        # Scale test: 2.0 mm paper gap fails at 1:1 (threshold 15 mm) and passes at 1:10 (threshold 1.5 mm).
        d_scale = ezdxf.new("R2018")
        ms = d_scale.modelspace()
        ms.add_lwpolyline([(0, 0), (10, 0), (10, 10), (0, 10)], close=True, dxfattribs={"layer": "结构轮廓_粗"})
        ms.add_lwpolyline([(12, 0), (22, 0), (22, 10), (12, 10)], close=True, dxfattribs={"layer": "结构轮廓_粗"})
        p_scale = tmp_path / "scale.dxf"
        d_scale.saveas(p_scale)
        assert inspect_drawing(p_scale)["member_clearance_ok"] is False
        assert inspect_drawing(p_scale, scale=10.0)["member_clearance_ok"] is True

        # FULL_PASS: clean GB sheet + separated closed members + rendered DIMENSION
        doc, _ = create_gb_doc(sheet="A3L", std="struct", title="满格通过样图", dwg_no="S-02")
        msp = doc.modelspace()
        msp.add_lwpolyline([(50, 100), (90, 100), (90, 140), (50, 140)], close=True, dxfattribs={"layer": "结构轮廓_粗"})
        msp.add_lwpolyline([(120, 100), (160, 100), (160, 140), (120, 140)], close=True, dxfattribs={"layer": "结构轮廓_粗"})
        msp.add_linear_dim(base=(70, 155), p1=(50, 140), p2=(90, 140), dimstyle="GB_DIM").render()
        p_full = tmp_path / "full_pass.dxf"
        doc.saveas(p_full)
        r_full = inspect_drawing(p_full)
        assert r_full["quality_gates"]["all_clean"] is True, r_full["issues"]
        assert r_full["audit_grade"] == "FULL_PASS", r_full["blind_spot_notices"]
        assert r_full["verified_complete"] is True


class TestSteelTrussConstructiveAssertions:
    def test_all_10_v41_constructive_assertions(self):
        import steel_truss_helper as st

        # 1. Node topology & cross-view back_side consistency
        assert st.assert_node_topology(
            "U7", ["U1", "U2", "V1"], ["U1", "U2", "V1"],
            view_back_sides={"U1": {"elev": "up", "detail": "up"}},
        )["ok"] is True
        assert st.assert_node_topology("U7", ["U1", "U2", "V1"], ["U1", "U2"])["ok"] is False
        assert st.assert_node_topology(
            "U7", ["U1", "U2"], ["U1", "U2"],
            view_back_sides={"U1": {"elev": "up", "detail": "down"}},
        )["ok"] is False

        # 2. Unequal angle short-legs-back-to-back section orientation
        assert st.assert_unequal_angle_section_orientation(260.0, 80.0, 125.0, 80.0, 10.0)["ok"] is True
        r_flip = st.assert_unequal_angle_section_orientation(170.0, 125.0, 125.0, 80.0, 10.0)
        assert r_flip["ok"] is False and r_flip["orientation_flipped"] is True

        # 3. Support elevation clearance & stiffener non-interference
        chord_poly = [(0, 20), (300, 20), (300, 100), (0, 100)]
        stiff_ok = [(10, 0), (20, 0), (20, 18), (10, 18)]
        stiff_bad = [(10, 0), (20, 0), (20, 60), (10, 60)]
        assert st.assert_support_elevation_clearance(20.0, 20.0, chord_poly=chord_poly, stiffener_polys=[stiff_ok])["ok"] is True
        assert st.assert_support_elevation_clearance(15.0, 20.0)["ok"] is False
        assert st.assert_support_elevation_clearance(20.0, 20.0, chord_poly=chord_poly, stiffener_polys=[stiff_bad])["ok"] is False

        # 4. Weld arrow tip on real seam
        gusset = [(0, 0), (200, 0), (200, 200), (0, 200)]
        member = [(50, 50), (260, 50), (260, 120), (50, 120)]
        assert st.assert_weld_arrow_on_seam((120.0, 50.4), member, gusset)["ok"] is True
        assert st.assert_weld_arrow_on_seam((120.0, 45.0), member, gusset)["ok"] is False

        # 5. Stiffener cope orientation
        stiff_coped = [(20, 0), (100, 0), (100, 180), (0, 180), (0, 20)]
        stiff_wrong = [(0, 0), (80, 0), (100, 20), (100, 180), (0, 180)]
        assert st.assert_stiffener_cope_orientation(stiff_coped, (0, 0))["ok"] is True
        assert st.assert_stiffener_cope_orientation(stiff_wrong, (0, 0))["ok"] is False

        # 6. Splice weld gap deduction (independent 2*hf per side)
        assert st.assert_splice_weld_gap_deduction(500.0, 10.0, 6.0, 240.0, 240.0, required_eff_per_side_mm=220.0)["ok"] is True
        assert st.assert_splice_weld_gap_deduction(500.0, 10.0, 6.0, 250.0, 250.0)["ok"] is False
        assert st.assert_splice_weld_gap_deduction(500.0, 50.0, 8.0, 220.0, 220.0, required_eff_per_side_mm=210.0)["ok"] is False

        # 7. Member embedment length (>= lw + 2*hf and end >= 15 mm from edge)
        assert st.assert_member_embedment_length(180.0, 160.0, 6.0, weld_end_to_plate_edge_mm=20.0)["ok"] is True
        assert st.assert_member_embedment_length(165.0, 160.0, 6.0)["ok"] is False
        assert st.assert_member_embedment_length(180.0, 160.0, 6.0, weld_end_to_plate_edge_mm=10.0)["ok"] is False

        # 8. Support gusset-stiffener 4-place height sync
        assert st.assert_support_gusset_stiffener_height_sync(
            {"main_elevation": 470, "stiffener_diagram": 470, "side_section": 470, "note_text": 470}
        )["ok"] is True
        assert st.assert_support_gusset_stiffener_height_sync(
            {"main_elevation": 470, "stiffener_diagram": 410, "side_section": 470, "note_text": 470}
        )["ok"] is False

        # 9. Anchor washer clearance & a1/b1 half-width sync
        assert st.assert_anchor_washer_clearance(
            440.0, 400.0, 90.0, 150.0, 80.0, calc_half_width_a1_mm=220.0, calc_half_width_b1_mm=200.0
        )["ok"] is True
        assert st.assert_anchor_washer_clearance(440.0, 400.0, 90.0, 115.0, 80.0)["ok"] is False
        assert st.assert_anchor_washer_clearance(440.0, 400.0, 90.0, 190.0, 80.0)["ok"] is False
        assert st.assert_anchor_washer_clearance(440.0, 400.0, 90.0, 150.0, 80.0, calc_half_width_a1_mm=180.0)["ok"] is False

        # 10. Purlinless ridge top clearance & weld symbol consistency
        ridge_lines = [((-300, 100), (0, 150)), ((0, 150), (300, 100))]
        ridge_ok = [(-150, 0), (150, 0), (150, 120), (0, 145), (-150, 120)]
        ridge_bad = [(-150, 0), (150, 0), (150, 120), (0, 165), (-150, 120)]
        assert st.assert_purlinless_ridge_and_weld_symbols(
            ridge_ok, ridge_lines,
            weld_symbols=[{"name": "U1", "double_sided": True, "symbol_sides": "both", "hf_mm": 6}],
        )["ok"] is True
        assert st.assert_purlinless_ridge_and_weld_symbols(ridge_bad, ridge_lines)["ok"] is False
        assert st.assert_purlinless_ridge_and_weld_symbols(
            ridge_ok, ridge_lines,
            weld_symbols=[{"name": "U1", "double_sided": True, "symbol_sides": "single", "hf_mm": 6}],
        )["ok"] is False


class TestGB50010BentBarSingleSource:
    def test_bent_bar_single_source_and_blocks_total_length_cheat(self):
        import gb50010_helper as gb10

        bar_elev = gb10.compute_bent_bar_segments(
            0.0, 6000.0, 40.0, 460.0,
            bends=[
                {"x_bot_mm": 1200.0, "direction": "left", "angle_deg": 45.0},
                {"x_bot_mm": 4800.0, "direction": "right", "angle_deg": 45.0},
            ],
            bar_id="N2",
            left_hook_mm=150.0,
            right_hook_mm=150.0,
        )
        assert bar_elev["ok"] is True
        assert bar_elev["standard_ref"] == "GB 50010-2010(2015)"
        assert len(bar_elev["segments"]) == 7
        assert bar_elev["bend_points"][0]["x_top_mm"] == 780.0
        assert bar_elev["bend_points"][1]["x_top_mm"] == 5220.0

        bar_detail_ok = [
            {**s, "p1": [s["p1"][0], s["p1"][1] - 800.0], "p2": [s["p2"][0], s["p2"][1] - 800.0]}
            for s in bar_elev["segments"]
        ]
        assert gb10.assert_elevation_detail_bar_sync(bar_elev, bar_detail_ok, require_x_aligned=True)["ok"] is True

        # Left-minus / right-plus total-length-preserving drift MUST be caught.
        bar_detail_cheat = [dict(s) for s in bar_elev["segments"]]
        bar_detail_cheat[1]["length_mm"] -= 100.0
        bar_detail_cheat[1]["dx_mm"] -= 100.0
        bar_detail_cheat[5]["length_mm"] += 100.0
        bar_detail_cheat[5]["dx_mm"] += 100.0
        sync_cheat = gb10.assert_elevation_detail_bar_sync(bar_elev, bar_detail_cheat)
        assert sync_cheat["ok"] is False
        assert sync_cheat["total_preserved_segment_mismatch"] is True
