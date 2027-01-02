"""Deliverable checklist guard tests: no empty/perfunctory evidence, scale deviation & binary checks."""
from __future__ import annotations

import json
from pathlib import Path

from PIL import Image


def _write(path: Path, items) -> Path:
    path.write_text(json.dumps({"items": items}, ensure_ascii=False, indent=2), encoding="utf-8")
    return path


def test_valid_checklist_passes(tmp_path: Path):
    from checklist_guard import check_checklist

    ev = tmp_path / "evidence.txt"
    ev.write_text("实测：梁 L1 截面 300×700，配筋 4C25；图纸 D-01 已核对。", encoding="utf-8")
    img = tmp_path / "evidence.png"
    Image.new("RGB", (32, 32), "white").save(img)
    mf = _write(tmp_path / "checklist.json", [
        {
            "id": "beam-formula",
            "status": "IMPLEMENTED",
            "evidence_file": "evidence.txt",
            "evidence_detail": "按 GB 50010 计算简支梁跨中弯矩并与手算 90 kN·m 对照通过。",
            "required_scale": "1:100",
            "actual_scale": "1:100",
        },
        {
            "id": "case-insensitive-binary",
            "status": " implemented ",
            "evidence_file": "evidence.png",
            "evidence_detail": "二进制截图证据非空，节点与标题栏清晰可读。",
        },
        {
            "id": "manual-note",
            "status": "waived_by_user",
            "waiver_reason": "用户明确同意由现场工程师复核，不留插件自动验算记录。",
        },
    ])
    r = check_checklist(mf)
    assert r["ok"] is True, r
    assert r["errors"] == []
    assert r["total_items"] == 3
    assert r["status_counts"]["IMPLEMENTED"] == 2
    assert r["status_counts"]["WAIVED_BY_USER"] == 1
    assert len(r["sha256"]) == 64


def test_red_light_violations_are_all_reported(tmp_path: Path):
    from checklist_guard import check_checklist

    empty = tmp_path / "empty.txt"
    empty.write_text("", encoding="utf-8")
    empty_png = tmp_path / "zero.png"
    empty_png.write_bytes(b"")
    real = tmp_path / "real.txt"
    real.write_text("实测：剖面 1:50 出图，节点详图 A3-04 已核对，尺寸链闭合。", encoding="utf-8")
    mf = _write(tmp_path / "bad.json", [
        {"id": "no-evidence", "status": "IMPLEMENTED", "evidence_detail": "已经全部认真完成并截图保存了。"},
        {"id": "perfunctory-detail", "status": "IMPLEMENTED", "evidence_file": "empty.txt", "evidence_detail": "done"},
        {"id": "too-short-detail", "status": "IMPLEMENTED", "evidence_file": "empty.txt", "evidence_detail": "完成"},
        {"id": "zero-png", "status": "IMPLEMENTED", "evidence_file": "zero.png",
         "evidence_detail": "零字节图片文件应当被拦截而不是放行。"},
        {"id": "scale-mismatch", "status": "IMPLEMENTED", "evidence_file": "empty.txt",
         "evidence_detail": "平面图出图比例改成了 1:150，以适配 A3 图幅。", "required_scale": "1:100", "actual_scale": "1:150"},
        {"id": "scale-mismatch-note-ok", "status": "IMPLEMENTED", "evidence_file": "real.txt",
         "evidence_detail": "经协商将剖面按 1:50 出图，节点详图另附，尺寸链保持闭合。", "required_scale": "1:100", "actual_scale": "1:50",
         "scale_deviation_note": "用户书面确认剖面采用 1:50，详图见 A3-04。"},
        {"id": "planned", "status": "PLANNED"},
        {"id": "missing", "status": "MISSING"},
        {"id": "waived-short", "status": "WAIVED_BY_USER", "waiver_reason": "用户同意"},
        {"id": "bogus", "status": "DONE", "evidence_detail": "应该不会被接受的状态"},
    ])
    r = check_checklist(mf)
    assert r["ok"] is False
    by_id = {}
    for e in r["errors"]:
        by_id.setdefault(e["id"], set()).add(e["code"])
    assert "EVIDENCE_FILE_MISSING" in by_id["no-evidence"]
    assert "EVIDENCE_DETAIL_PERFUNCTORY" in by_id["perfunctory-detail"]
    assert "EVIDENCE_FILE_EMPTY" in by_id["perfunctory-detail"]
    assert "EVIDENCE_DETAIL_TOO_SHORT" in by_id["too-short-detail"]
    assert "EVIDENCE_FILE_EMPTY" in by_id["zero-png"]
    assert "SCALE_DEVIATION_NOTE_REQUIRED" in by_id["scale-mismatch"]
    assert "scale-mismatch-note-ok" not in by_id
    assert "NOT_DELIVERED" in by_id["planned"] and "NOT_DELIVERED" in by_id["missing"]
    assert "WAIVER_REASON_TOO_SHORT" in by_id["waived-short"]
    assert "INVALID_STATUS" in by_id["bogus"]


def test_empty_evidence_file_fails_even_with_substantive_detail(tmp_path: Path):
    from checklist_guard import check_checklist

    (tmp_path / "empty.txt").write_text("  \n\t", encoding="utf-8")
    mf = _write(tmp_path / "c.json", [{
        "id": "empty-evidence", "status": "IMPLEMENTED", "evidence_file": "empty.txt",
        "evidence_detail": "已按 GB 50017 复核 45 根杆件并输出完整计算书与图表证据。",
    }])
    r = check_checklist(mf)
    assert r["ok"] is False
    assert any(e["code"] == "EVIDENCE_FILE_EMPTY" for e in r["errors"])


def test_empty_or_missing_checklist_fails(tmp_path: Path):
    from checklist_guard import check_checklist

    missing = check_checklist(tmp_path / "nope.json")
    assert missing["ok"] is False and missing["errors"][0]["code"] == "CHECKLIST_NOT_FOUND"
    empty = _write(tmp_path / "e.json", [])
    r = check_checklist(empty)
    assert r["ok"] is False and any(e["code"] == "EMPTY_CHECKLIST" for e in r["errors"])
    bad = tmp_path / "bad.json"
    bad.write_text("{not json", encoding="utf-8")
    r2 = check_checklist(bad)
    assert r2["ok"] is False and r2["errors"][0]["code"] == "CHECKLIST_UNREADABLE"


def test_done_word_is_not_flagged_inside_other_words(tmp_path: Path):
    from checklist_guard import check_checklist

    ev = tmp_path / "e.txt"
    ev.write_text("ok", encoding="utf-8")
    mf = _write(tmp_path / "ok.json", [{
        "id": "a", "status": "IMPLEMENTED", "evidence_file": "e.txt",
        "evidence_detail": "The windowed calculation was undone and rerun after fixing the load case.",
    }])
    r = check_checklist(mf)
    assert r["ok"] is True, r


def test_cli_verify_checklist_and_review_integration(tmp_path: Path, py_script):
    bad = _write(tmp_path / "bad.json", [{"id": "x", "status": "PLANNED"}])
    proc, data = py_script("cad_bridge.py", "verify-checklist", bad)
    assert proc.returncode == 1 and data["ok"] is False and data["errors"]

    img = tmp_path / "crop.png"
    Image.new("RGB", (32, 32), "white").save(img)
    manifest = tmp_path / "visual_review_manifest.json"
    manifest.write_text(json.dumps({"items": [{
        "image": str(img), "name": "crop", "status": "VERIFIED_PASS",
        "visible_facts": "平面图轴网尺寸文字均清晰未被裁切，构件边线与标注完整。",
    }]}, ensure_ascii=False), encoding="utf-8")
    proc2, data2 = py_script("cad_bridge.py", "verify-review", manifest, "--checklist", bad)
    assert proc2.returncode == 1 and data2["ok"] is False
    assert data2["checklist_guard"]["ok"] is False
    good = _write(tmp_path / "good.json", [{
        "id": "ok", "status": "WAIVED_BY_USER",
        "waiver_reason": "用户明确同意本项由人工复核并已签字确认。",
    }])
    proc3, data3 = py_script("cad_bridge.py", "verify-review", manifest, "--checklist", good)
    assert proc3.returncode == 0 and data3["ok"] is True and data3["checklist_guard"]["ok"] is True
