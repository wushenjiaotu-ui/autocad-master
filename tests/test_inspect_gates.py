"""Inspection gate tests: CJK width, frame lines, bulged LWPOLYLINE, member clearance, all_clean & audit_grade."""
from __future__ import annotations

from pathlib import Path

import ezdxf


def _new_doc():
    doc = ezdxf.new("R2010")
    doc.units = 4
    return doc


def _collision_drawing(path: Path) -> Path:
    doc = _new_doc()
    msp = doc.modelspace()
    doc.layers.add("文字标注", color=7)
    doc.layers.add("标注引线", color=3)
    doc.layers.add("斜杆", color=2)
    doc.layers.add("图框标题栏", color=8)

    # (1) Long CJK label: a leader line passes through the rightmost fullwidth tail.
    msp.add_text("节点板 -10×400×375（下口200）", dxfattribs={"layer": "文字标注", "height": 3.5}).set_placement((50, 100))
    msp.add_line((104, 92), (104, 112), dxfattribs={"layer": "标注引线"})

    # (2) Text crossing a frame/title-block border line.
    msp.add_text("FRAME CROSS", dxfattribs={"layer": "文字标注", "height": 3.5}).set_placement((10, 50))
    msp.add_line((30, 42), (30, 68), dxfattribs={"layer": "图框标题栏"})

    # (3) Slanted member drawn as a bulged LWPOLYLINE whose arc crosses the text box.
    msp.add_lwpolyline([(140, 30, 0, 0, 0.5), (180, 110, 0, 0, 0)], format="xyseb", dxfattribs={"layer": "斜杆"})
    msp.add_text("BULGE斜杆", dxfattribs={"layer": "文字标注", "height": 3.5}).set_placement((172, 52))

    # (4) Rotated text crossing a vertical line.
    msp.add_text("ROTATE45", dxfattribs={"layer": "文字标注", "height": 3.5, "rotation": 45.0}).set_placement((255, 60))
    msp.add_line((264, 45), (264, 85), dxfattribs={"layer": "标注引线"})

    doc.saveas(path)
    return path


def test_text_line_collisions_catch_cjk_tail_frame_bulge_and_rotation(tmp_path: Path):
    from cad_bridge import inspect_drawing

    path = _collision_drawing(tmp_path / "collisions.dxf")
    r = inspect_drawing(path)
    assert r["ok"] is True
    cols = r["issues"]["text_line_collisions"]
    layers = {c["line_layer"] for c in cols}
    texts = {c["text"] for c in cols}
    assert "标注引线" in layers, cols
    assert any("节点板" in t for t in texts), cols
    assert "图框标题栏" in layers, cols
    assert any("FRAME" in t for t in texts), cols
    assert "斜杆" in layers, cols
    assert any("BULGE" in t for t in texts), cols
    assert any("ROTATE45" in t for t in texts), cols


def test_fullwidth_bracket_label_tail_against_frame_and_slanted_edge(tmp_path: Path):
    """Field fixture: full-width bracket tail hits frame and slanted members."""
    from cad_bridge import inspect_drawing

    doc = _new_doc()
    msp = doc.modelspace()
    for name in ("文字标注", "图框标题栏", "斜杆"):
        doc.layers.add(name, color=7)
    label = "节点板 -10×400×375（下口200）"
    msp.add_text(label, dxfattribs={"layer": "文字标注", "height": 3.5}).set_placement((100, 80))
    msp.add_line((151, 72), (151, 88), dxfattribs={"layer": "图框标题栏"})
    msp.add_line((150, 70), (160, 110), dxfattribs={"layer": "斜杆"})
    path = tmp_path / "fullwidth_fixture.dxf"
    doc.saveas(path)

    r = inspect_drawing(path)
    cols = r["issues"]["text_line_collisions"]
    hits = [c for c in cols if c["text"] == label and c["line_layer"] in ("图框标题栏", "斜杆")]
    assert {c["line_layer"] for c in hits} == {"图框标题栏", "斜杆"}, cols
    assert r["quality_gates"]["text_line_collisions"] >= 2
    assert r["quality_gates"]["all_clean"] is False
    assert r["audit_grade"] == "FAIL"


def test_box_estimator_cjk_wider_than_ascii_and_rotates():
    from cad_bridge import _approx_text_box

    doc = _new_doc()
    msp = doc.modelspace()
    cjk = msp.add_text("节点板", dxfattribs={"height": 10.0})
    box_cjk = _approx_text_box(cjk)
    ascii_t = msp.add_text("ABCDEF", dxfattribs={"height": 10.0})
    box_ascii = _approx_text_box(ascii_t)
    assert box_cjk is not None and box_ascii is not None
    assert (box_cjk[2] - box_cjk[0]) >= 3 * 10.0
    assert (box_cjk[2] - box_cjk[0]) > 0.5 * (box_ascii[2] - box_ascii[0])

    rot = msp.add_text("ROTATE45", dxfattribs={"height": 3.5, "rotation": 45.0})
    rot.set_placement((100, 100))
    box_rot = _approx_text_box(rot)
    assert box_rot is not None
    x0, y0, x1, y1 = box_rot
    assert x1 - x0 > 5.0 and y1 - y0 > 5.0

    centered = msp.add_text("CENTERED", dxfattribs={"height": 3.5})
    centered.set_placement((200, 50), align=ezdxf.enums.TextEntityAlignment.MIDDLE_CENTER)
    b = _approx_text_box(centered)
    assert b is not None
    assert b[0] < 200 < b[2] and b[1] < 50 < b[3]


def _add_square(msp, x, y, size, layer):
    msp.add_lwpolyline([(x, y), (x + size, y), (x + size, y + size), (x, y + size)], close=True,
                       dxfattribs={"layer": layer})


def _member_drawing(path: Path, gap: float) -> Path:
    doc = _new_doc()
    msp = doc.modelspace()
    doc.layers.add("结构轮廓_粗", color=7)
    doc.layers.add("文字标注", color=3)
    _add_square(msp, 0, 0, 100, "结构轮廓_粗")
    _add_square(msp, 100 + gap, 0, 100, "结构轮廓_粗")
    msp.add_text("MEMBER", dxfattribs={"layer": "文字标注", "height": 5}).set_placement((5, 150))
    doc.saveas(path)
    return path


def test_member_clearance_within_15mm_forces_all_clean_false_and_fail(tmp_path: Path):
    from cad_bridge import inspect_drawing

    r = inspect_drawing(_member_drawing(tmp_path / "gap8.dxf", 8.0))
    qg = r["quality_gates"]
    assert qg["member_clearance_checked"] is True
    violations = qg["member_clearance_violations"]
    assert len(violations) == 1, violations
    v = violations[0]
    assert v["clearance_mm"] == 8.0
    assert v["threshold_mm"] == 15.0
    assert {v["layer_a"], v["layer_b"]} == {"结构轮廓_粗"}
    assert v["handle_a"] != v["handle_b"]
    assert r["member_clearance_violations"] == violations
    assert len(r["issues"]["member_clearance_violations"]) == 1
    # v4.1 contract: hard member clearance violation forces all_clean=False & audit_grade="FAIL".
    assert r["member_clearance_ok"] is False
    assert r["structure_clean"] is False
    assert r["quality_gates"]["all_clean"] is False
    assert r["audit_grade"] == "FAIL"


def test_member_clearance_6_4mm_field_fixture(tmp_path: Path):
    from cad_bridge import inspect_drawing

    r = inspect_drawing(_member_drawing(tmp_path / "gap6_4.dxf", 6.4))
    qg = r["quality_gates"]
    assert qg["member_clearance_checked"] is True
    assert len(qg["member_clearance_violations"]) == 1
    v = qg["member_clearance_violations"][0]
    assert v["clearance_mm"] == 6.4 and v["threshold_mm"] == 15.0
    assert v["overlap"] is False
    assert r["member_clearance_ok"] is False
    assert r["quality_gates"]["all_clean"] is False
    assert r["audit_grade"] == "FAIL"


def test_member_clearance_30mm_is_clean(tmp_path: Path):
    from cad_bridge import inspect_drawing

    r = inspect_drawing(_member_drawing(tmp_path / "gap30.dxf", 30.0))
    qg = r["quality_gates"]
    assert qg["member_clearance_checked"] is True
    assert qg["member_clearance_violations"] == []
    assert r["member_clearance_ok"] is True
    assert r["quality_gates"]["all_clean"] is True
    assert not any("成员净距" in n or "构件净距" in n for n in r["blind_spot_notices"])


def test_no_member_layer_emits_explicit_blind_spot_notice(tmp_path: Path):
    from cad_bridge import inspect_drawing

    doc = _new_doc()
    msp = doc.modelspace()
    msp.add_line((0, 0), (100, 0))
    p = tmp_path / "no_member.dxf"
    doc.saveas(p)
    r = inspect_drawing(p)
    qg = r["quality_gates"]
    assert qg["member_clearance_checked"] is False
    assert qg["member_clearance_violations"] == []
    assert any("未执行构件净距核验" in n for n in qg["blind_spot_notices"])
    assert any("未执行构件净距核验" in n for n in r["blind_spot_notices"])
    assert r["member_clearance_ok"] is None
    assert r["audit_grade"] == "PARTIAL_PASS_WITH_BLIND_SPOTS"
    assert r["verified_complete"] is False


def test_dimension_and_entity_counters_in_full_and_summary(tmp_path: Path):
    from cad_bridge import inspect_drawing

    doc = _new_doc()
    msp = doc.modelspace()
    msp.add_line((0, 0), (100, 0))
    msp.add_line((0, 20), (100, 20))
    msp.add_circle((50, 50), 10)
    msp.add_text("NOTE", dxfattribs={"height": 3.5}).set_placement((5, 70))
    msp.add_linear_dim(base=(0, -10), p1=(0, 0), p2=(100, 0), dxfattribs={"layer": "0"}).render()
    p = tmp_path / "counts.dxf"
    doc.saveas(p)
    full = inspect_drawing(p)
    assert full["dimension_count"] == 1
    assert full["text_count"] == 1
    assert full["line_count"] == full["check_stats"]["line_count"] == 2
    assert full["circle_count"] == 1
    summ = inspect_drawing(p, summary_only=True)
    for key in ("dimension_count", "text_count", "line_count", "circle_count"):
        assert summ[key] == full[key], key
        assert summ["quality_gates"][key] == full[key], key


def test_new_gb_summary_regression(tmp_path: Path, py_script):
    out = tmp_path / "new-gb.dxf"
    proc, data = py_script("cad_bridge.py", "new-gb", "--out", out)
    assert proc.returncode == 0 and data["ok"] is True, proc.stderr[-800:]
    proc2, j = py_script("cad_bridge.py", "inspect", out, "--summary")
    assert proc2.returncode == 0 and j is not None and j["ok"] is True
    for key in ("dimension_count", "text_count", "line_count", "circle_count"):
        assert key in j, key
        assert key in j["quality_gates"], key
    assert j["dimension_count"] == 0 and j["text_count"] >= 1
    assert j["quality_gates"]["all_clean"] is True
    assert j["audit_grade"] == "PARTIAL_PASS_WITH_BLIND_SPOTS"
    assert j["verified_complete"] is False
