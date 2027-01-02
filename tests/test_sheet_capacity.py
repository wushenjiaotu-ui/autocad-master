"""Sheet-capacity budget (2D shelf packing, dual scale, margins, overflow) and DXF panel merging tests."""
from __future__ import annotations

import json
from pathlib import Path

import ezdxf
import pytest


def test_a3_clear_area_and_simple_ok():
    from cad_layout_helper import check_sheet_capacity

    r = check_sheet_capacity("A3L", [{"name": "v1", "width": 2000, "height": 1000, "scale": "1:50"}])
    assert r["ok"] is True
    assert r["sheet"] == "A3L"
    assert r["paper_mm"]["width"] == 420.0 and r["paper_mm"]["height"] == 297.0
    assert r["margins_mm"] == {"left": 24.0, "right": 24.0, "top": 19.0, "bottom": 19.0}
    assert r["clear_mm"]["width"] == pytest.approx(372.0)
    assert r["clear_mm"]["height"] == pytest.approx(259.0)
    v = r["views"][0]
    assert v["drawn_mm"] == {"width": pytest.approx(40.0), "height": pytest.approx(20.0)}
    assert v["fits"] is True and v["overflow_width_mm"] == 0 and v["overflow_height_mm"] == 0
    assert v["required_scale"] == "1:50"
    assert r["all_views_fit"] is True and r["overflow_views"] == []
    assert r["can_pack_2d"] is True
    assert r["verdict"] == "OK" and r["strict_ok"] is True
    assert r["occupancy_ratio"] == pytest.approx(800 / (372 * 259), rel=1e-4)
    assert r["view_count"] == 1


def test_overflow_reverse_inference_to_larger_sheet_and_smaller_scale():
    from cad_layout_helper import check_sheet_capacity

    r = check_sheet_capacity("A3L", [{"name": "plan", "width": 60000, "height": 40000, "scale": "1:100"}])
    v = r["views"][0]
    assert v["fits"] is False
    assert v["drawn_mm"]["width"] == pytest.approx(600.0)
    assert v["drawn_mm"]["height"] == pytest.approx(400.0)
    assert v["overflow_width_mm"] == pytest.approx(228.0)
    assert v["overflow_height_mm"] == pytest.approx(141.0)
    assert v["min_standard_sheet_for_original_scale"] == "A1L"
    assert v["max_feasible_standard_scale"] == "1:200"
    assert r["min_standard_sheet_for_original_scale"] == "A1L"
    assert r["all_views_fit"] is False and r["overflow_views"] == ["plan"]
    assert r["strict_ok"] is False and r["verdict"] == "RECOMMEND_SPLIT_SHEET"
    assert r["recommendation"]["action"] == "ENLARGE_SHEET_OR_REDUCE_SCALE"


def test_2d_packing_catches_low_area_unpackable_layout_and_dual_scale():
    from cad_layout_helper import check_sheet_capacity

    # Two 210x135 views on A3L (clear 372x259): area ratio ~0.588 (<0.65),
    # yet neither side-by-side (420 > 372) nor stacked (270 > 259) fits in 2D!
    r = check_sheet_capacity("A3L", [
        {"name": "panel_a", "width": 210, "height": 135, "scale": 1},
        {"name": "panel_b", "width": 210, "height": 135, "scale": 1},
    ])
    assert r["occupancy_ratio"] < 0.65
    assert r["all_views_fit"] is True
    assert r["can_pack_2d"] is False
    assert r["strict_ok"] is False
    assert r["verdict"] in ("CANNOT_PACK_2D", "RECOMMEND_SPLIT_SHEET")

    # Dual-scale view (scale_x != scale_y) + padding
    dual = check_sheet_capacity("A3L", [{
        "name": "truss_dual", "width": 21000, "height": 2400,
        "scale_x": "1:100", "scale_y": "1:50", "pad_w": 10.0, "pad_h": 8.0,
    }])
    assert dual["ok"] is True
    # pad_w/pad_h apply symmetrically on both sides: 210 + 2*10 = 230, 48 + 2*8 = 64
    assert dual["views"][0]["drawn_mm"]["width"] == pytest.approx(230.0)
    assert dual["views"][0]["drawn_mm"]["height"] == pytest.approx(64.0)
    assert dual["strict_ok"] is True


def test_verdict_thresholds_ok_tight_split():
    from cad_layout_helper import check_sheet_capacity

    ok = check_sheet_capacity("A3L", [{"width": 28000, "height": 20000, "scale": 100}])
    assert ok["occupancy_ratio"] == pytest.approx(56000 / 96348, rel=1e-4)
    assert ok["verdict"] == "OK"

    tight = check_sheet_capacity("A3L", [{"width": 33000, "height": 20000, "scale": 100}])
    assert 0.65 <= tight["occupancy_ratio"] <= 0.78
    assert tight["verdict"] == "TIGHT_LAYOUT"
    assert tight["strict_ok"] is True

    split = check_sheet_capacity("A3L", [{"width": 40000, "height": 20000, "scale": 100}])
    assert split["occupancy_ratio"] == pytest.approx(0.8303, abs=0.001)
    assert split["verdict"] == "RECOMMEND_SPLIT_SHEET" and split["strict_ok"] is False


def test_scale_forms_and_paper_sizes():
    from cad_layout_helper import check_sheet_capacity

    a = check_sheet_capacity("A2L", [{"width": 20000, "height": 10000, "scale": 100}])
    b = check_sheet_capacity("A2L", [{"width": 20000, "height": 10000, "scale": "1:100"}])
    c = check_sheet_capacity("A2L", [{"width": 20000, "height": 10000, "scale": 0.01}])
    for d in (a, b, c):
        assert d["views"][0]["drawn_mm"]["width"] == pytest.approx(200.0)
    assert a["clear_mm"]["width"] == pytest.approx(546.0) and a["clear_mm"]["height"] == pytest.approx(382.0)
    a1 = check_sheet_capacity("A1L", [{"width": 1000, "height": 500}])
    assert a1["clear_mm"]["width"] == pytest.approx(793.0) and a1["clear_mm"]["height"] == pytest.approx(556.0)
    assert a1["views"][0]["scale_denominator"] == 1.0
    a4 = check_sheet_capacity("A4P", [{"width": 100, "height": 50}])
    assert a4["clear_mm"]["width"] == pytest.approx(162.0) and a4["clear_mm"]["height"] == pytest.approx(259.0)
    custom = check_sheet_capacity((500, 350), [{"width": 100, "height": 50}], margins={"left": 10, "right": 10, "top": 10, "bottom": 10})
    assert custom["clear_mm"]["width"] == pytest.approx(480.0) and custom["clear_mm"]["height"] == pytest.approx(330.0)


def test_invalid_inputs_raise():
    from cad_layout_helper import check_sheet_capacity

    with pytest.raises(ValueError):
        check_sheet_capacity("A3L", [])
    with pytest.raises(ValueError):
        check_sheet_capacity("A3L", [{"name": "x", "width": 0, "height": 10}])
    with pytest.raises(ValueError):
        check_sheet_capacity("A9Z", [{"width": 10, "height": 10}])
    with pytest.raises(ValueError):
        check_sheet_capacity("A3L", [{"width": 10, "height": 10, "scale": "abc"}])


def test_merge_dxf_panels_preserves_dimension_geometry(tmp_path: Path):
    from cad_bridge import inspect_drawing
    from cad_layout_helper import merge_dxf_panels

    p1 = tmp_path / "panel1.dxf"
    d1 = ezdxf.new("R2018")
    d1.modelspace().add_line((0, 0), (100, 0), dxfattribs={"layer": "结构轮廓_粗"})
    d1.modelspace().add_linear_dim(base=(50, 20), p1=(0, 0), p2=(100, 0)).render()
    d1.saveas(p1)

    p2 = tmp_path / "panel2.dxf"
    d2 = ezdxf.new("R2018")
    d2.modelspace().add_line((0, 0), (80, 0), dxfattribs={"layer": "结构轮廓_粗"})
    d2.modelspace().add_linear_dim(base=(40, 20), p1=(0, 0), p2=(80, 0)).render()
    d2.saveas(p2)

    merged = tmp_path / "merged.dxf"
    base_doc = ezdxf.new("R2018")
    res = merge_dxf_panels(
        base_doc,
        [{"path": str(p1), "insert": (20, 20)}, {"path": str(p2), "insert": (160, 20)}],
    )
    base_doc.saveas(merged)
    assert res["ok"] is True and merged.is_file()
    insp = inspect_drawing(merged)
    assert insp["dimension_count"] >= 2
    assert insp["quality_gates"]["broken_dimension_blocks"] == 0


def test_cli_sheet_budget_and_json_file(tmp_path: Path, py_script):
    proc, data = py_script("cad_bridge.py", "sheet-budget", "--sheet", "A3L",
                           "--view", "plan,60000,40000,1:100")
    assert data is not None and data.get("ok") is True, proc.stderr[-500:]
    assert data["views"][0]["fits"] is False and data["strict_ok"] is False

    proc2, data2 = py_script("cad_bridge.py", "sheet-budget", "--sheet", "A3L",
                             "--view", "plan,60000,40000,1:100", "--strict")
    assert proc2.returncode == 1 and data2["strict_ok"] is False

    cfg = {
        "sheet": "A3L",
        "views": [
            {"name": "plan", "w": 60000, "h": 40000, "scale": "1:100"},
            {"name": "detail", "width": 2000, "height": 1000, "scale": "1:50"},
        ],
        "margins": [24, 24, 19, 19],
        "strict": True,
    }
    p = tmp_path / "sheet_budget.json"
    p.write_text(json.dumps(cfg, ensure_ascii=False), encoding="utf-8")
    proc3, data3 = py_script("cad_bridge.py", "sheet-budget", p)
    assert proc3.returncode == 1 and data3["ok"] is True and data3["strict_ok"] is False
    assert [v["name"] for v in data3["views"]] == ["plan", "detail"]

    ok_cfg = {"sheet_size": "A3L", "views": [{"name": "v1", "width": 2000, "height": 1000, "scale": "1:50"}]}
    p2 = tmp_path / "ok_budget.json"
    p2.write_text(json.dumps(ok_cfg), encoding="utf-8")
    proc4, data4 = py_script("cad_bridge.py", "sheet-budget", p2, "--strict")
    assert proc4.returncode == 0 and data4["strict_ok"] is True and data4["verdict"] == "OK"
