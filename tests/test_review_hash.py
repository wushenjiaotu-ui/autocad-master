"""Review evidence hash binding, cropped-text warning (incl. 2L125x80x10 regression), source-image & strict-blind."""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path

import ezdxf
from PIL import Image, ImageDraw

from cad_bridge import _configure_cjk_style, crop_drawing, verify_review_manifest


def _text_drawing(path: Path) -> Path:
    doc = ezdxf.new("R2010")
    doc.units = 4
    msp = doc.modelspace()
    msp.add_line((0, 0), (120, 0), dxfattribs={"layer": "0"})
    msp.add_text("ABCDEFGHIJKLMNOPQRSTUVWXYZ", dxfattribs={"height": 5.0}).set_placement((10, 5))
    doc.saveas(path)
    return path


def _manifest_verify_ready(manifest_path: Path):
    data = json.loads(manifest_path.read_text(encoding="utf-8"))
    for item in data["items"]:
        item["status"] = "VERIFIED_PASS"
        item["visible_facts"] = "局部放大图文字与线条完整清晰，轴号、尺寸数字与引线无裁切重叠。"
    manifest_path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    return data


def test_crop_records_hash_box_timestamp_and_warns_cut_text(tmp_path: Path):
    dxf = _text_drawing(tmp_path / "text.dxf")
    r = crop_drawing(dxf, tmp_path / "crops", [
        {"name": "cut_right", "box": [0, 0, 50, 20]},
        {"name": "full", "box": [0, 0, 120, 25]},
    ])
    assert r["ok"] is True, r
    mf = json.loads(Path(r["manifest"]).read_text(encoding="utf-8"))
    items = mf["items"]
    assert len(items) == 2
    for item in items:
        png = Path(item["image"])
        digest = hashlib.sha256(png.read_bytes()).hexdigest()
        assert item["image_sha256"] == digest
        assert len(item["image_sha256"]) == 64
        assert item["generated_at"]
        assert item["crop_box"] == ([0.0, 0.0, 50.0, 20.0] if item["name"] == "cut_right" else [0.0, 0.0, 120.0, 25.0])
    cut = next(c for c in r["crops"] if c["name"] == "cut_right")
    full = next(c for c in r["crops"] if c["name"] == "full")
    warn = cut["cropped_text_warning"]
    assert warn is not None and warn["count"] >= 1, cut
    assert any(it["edges"] and "right" in it["edges"] for it in warn["items"]), warn
    assert any("ABCDEFGHIJKLMNOPQRSTUVWXYZ".startswith(it["text"]) or "ABCDEFGHIJKLMNOPQRSTUVWXYZ" in it["text"] for it in warn["items"])
    assert full["cropped_text_warning"]["count"] == 0, full
    assert r["cropped_text_warning_count"] >= 1
    assert "cropp" in r["reminder"].lower() or "裁切" in r["reminder"]


def test_crop_tail_char_regression_2L125x80x10_auto_expand_and_source_image(tmp_path: Path):
    """Field regression: right crop edge slicing the tail of '2L125×80×10' must warn; --auto-expand clears it."""
    doc = ezdxf.new("R2018")
    _configure_cjk_style(doc, "GB_TEXT", "simsun.ttc")
    msp = doc.modelspace()
    msp.add_lwpolyline([(0, 0), (200, 0), (200, 100), (0, 100)], close=True, dxfattribs={"layer": "图框标题栏"})
    msp.add_text("", height=3.5, dxfattribs={"insert": (50, 50), "style": "GB_TEXT"})
    msp.add_text("2L125×80×10", height=4.0, dxfattribs={"insert": (80, 50), "style": "GB_TEXT"})
    dxf_path = tmp_path / "tail_clip.dxf"
    doc.saveas(dxf_path)

    src_png = tmp_path / "official_plot.png"
    im = Image.new("RGB", (800, 400), (255, 255, 255))
    dr = ImageDraw.Draw(im)
    dr.rectangle([0, 0, 799, 399], outline=(0, 0, 0), width=3)
    dr.rectangle([320, 160, 460, 240], fill=(220, 40, 40))
    im.save(src_png)

    # Box x1=105 slices the right tail of '2L125×80×10' (starts at x=80, calibrated width ~33 mm -> x1~113).
    r_clip = crop_drawing(
        dxf_path, tmp_path / "c1", [{"name": "tail", "box": [70, 40, 105, 65]}],
        source_image=src_png,
    )
    assert r_clip["ok"] is True
    tw = r_clip["crops"][0]["cropped_text_warning"]
    assert tw["count"] >= 1, tw
    assert any("2L125" in it["text"] and "right" in it["edges"] for it in tw["items"]), tw
    assert tw.get("empty_text_entities") == 1
    assert tw.get("skipped_unsupported_text", 0) == 0

    r_exp = crop_drawing(
        dxf_path, tmp_path / "c2", [{"name": "tail_exp", "box": [70, 40, 105, 65]}],
        source_image=src_png, auto_expand=True,
    )
    assert r_exp["ok"] is True
    assert r_exp["crops"][0]["cropped_text_warning"]["count"] == 0
    assert "auto_expanded_from" in r_exp["crops"][0]


def test_verify_passes_for_matching_hash_then_detects_tampering(tmp_path: Path):
    dxf = _text_drawing(tmp_path / "t3.dxf")
    out_dir = tmp_path / "crops"
    r = crop_drawing(dxf, out_dir, [{"name": "view", "box": [0, 0, 120, 25]}])
    manifest = Path(r["manifest"])
    data = _manifest_verify_ready(manifest)
    ok = verify_review_manifest(manifest)
    assert ok["ok"] is True, ok
    assert ok["image_hash_checked"] == 1 and ok["image_hash_mismatches"] == 0

    img = Path(data["items"][0]["image"])
    Image.new("RGB", (40, 40), "red").save(img)
    bad = verify_review_manifest(manifest)
    assert bad["ok"] is False
    assert bad["image_hash_mismatches"] == 1
    assert any(f["reason"] == "image_hash_mismatch" for f in bad["failures"]), bad


def test_strict_blind_enforces_quotes_facts_self_warning_and_anti_stamping(tmp_path: Path):
    dxf = _text_drawing(tmp_path / "sb.dxf")
    src_script = tmp_path / "draw_demo.py"
    src_script.write_text("# demo\n", encoding="utf-8")

    r = crop_drawing(
        dxf, tmp_path / "sb_crops",
        [{"name": f"v{i}", "box": [0, 0, 120, 25]} for i in range(4)],
        source_script=src_script,
    )
    manifest = Path(r["manifest"])
    data = json.loads(manifest.read_text(encoding="utf-8"))

    # (1) Missing text_quotes & geometry_facts -> strict-blind fails.
    for it in data["items"]:
        it["status"] = "VERIFIED_PASS"
        it["visible_facts"] = "图像清晰，线条与文字位置合理无明显碰撞。"
    manifest.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    r_fail = verify_review_manifest(manifest, strict_blind=True)
    assert r_fail["ok"] is False

    # (2) Identical copy-pasted facts across 4 items with same timestamp -> SUSPECT_BATCH_STAMPING.
    for it in data["items"]:
        it["text_quotes"] = ["ABCDEFGHIJKLMNOPQRSTUVWXYZ", "0"]
        it["geometry_facts"] = "主轮廓水平线段清晰居中，顶部字母标注完整落在图框以内无重叠无裁切。"
        it["reviewer_role"] = "author"
        it["updated_at"] = "2027-01-02T12:00:00+00:00"
    manifest.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    r_stamp = verify_review_manifest(manifest, strict_blind=True)
    assert r_stamp["ok"] is False
    assert any(f.get("reason") == "SUSPECT_BATCH_STAMPING" or f.get("code") == "SUSPECT_BATCH_STAMPING" for f in r_stamp["failures"]), r_stamp

    # (3) Distinct real observations + staggered timestamps + independent reviewer -> PASS.
    distinct_facts = [
        "局部图一：左侧起点零坐标附近无压线，字母序列从 A 到 Z 排列规整无截断。",
        "局部图二：中部区域基线长度约一百二十毫米，字符间距均匀且未触碰右边界。",
        "局部图三：上部留白充足，标高线与水平底线平行，无重复图元或异常残影。",
        "局部图四：右侧终点区域封闭干净，未见零长线段、溢框标注或错误图例符号。",
    ]
    for idx, it in enumerate(data["items"]):
        it["geometry_facts"] = distinct_facts[idx]
        it["visible_facts"] = distinct_facts[idx]
        it["reviewer_role"] = "independent_auditor"
        it["updated_at"] = f"2027-01-02T12:0{idx}:15+00:00"
    manifest.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    r_pass = verify_review_manifest(manifest, strict_blind=True)
    assert r_pass["ok"] is True, r_pass

    # (4) Stale script detection: touch source_script newer than export.
    future_ts = src_script.stat().st_mtime + 120
    os.utime(src_script, (future_ts, future_ts))
    r_stale = verify_review_manifest(manifest, strict_blind=True)
    assert r_stale["ok"] is False


def test_legacy_manifest_without_hash_still_verifies_with_warning(tmp_path: Path):
    img = tmp_path / "legacy.png"
    Image.new("RGB", (16, 16), "white").save(img)
    manifest = tmp_path / "manifest.json"
    manifest.write_text(json.dumps({"items": [{
        "image": str(img), "name": "legacy", "status": "VERIFIED_PASS",
        "visible_facts": "旧清单条目：文字清晰、尺寸链完整、边框无裁切、节点板标注可辨。",
    }]}, ensure_ascii=False), encoding="utf-8")
    r = verify_review_manifest(manifest)
    assert r["ok"] is True, r
    assert r["image_hash_checked"] == 0
    assert any(w.get("code") == "legacy_no_hash" for w in r["warnings"]), r


def test_raster_crop_hash_and_no_false_text_warning(tmp_path: Path):
    src = tmp_path / "raster.png"
    Image.new("RGB", (100, 100), "white").save(src)
    r = crop_drawing(src, tmp_path / "rout", [{"name": "half", "box": [10, 10, 60, 60]}], coord_mode="px")
    assert r["ok"] is True
    c = r["crops"][0]
    assert c["image_sha256"] == hashlib.sha256(Path(c["output"]).read_bytes()).hexdigest()
    assert c["cropped_text_warning"] is None
