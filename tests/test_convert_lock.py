"""Target-lock preflight for convert (.dwg): never unlink a locked target, report old variants."""
from __future__ import annotations

import ctypes
import json
from pathlib import Path
import sys

import pytest


pytestmark = pytest.mark.skipif(sys.platform != "win32", reason="Windows sharing-lock test")


def test_convert_locked_target_reports_old_variants(tmp_path: Path, py_script):
    target = tmp_path / "beam_plan.dwg"
    target.write_bytes(b"AC1032 locked target placeholder")
    old1 = tmp_path / "beam_plan_old.dwg"
    old1.write_bytes(b"old variant 1")
    old2 = tmp_path / "beam_plan_v2_最终版.dwg"
    old2.write_bytes(b"old variant 2")
    other = tmp_path / "another_plan.dwg"
    other.write_bytes(b"unrelated")
    src = tmp_path / "input.dwg"
    src.write_bytes(b"input placeholder")

    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.CreateFileW.restype = ctypes.c_void_p
    kernel32.CreateFileW.argtypes = [ctypes.c_wchar_p, ctypes.c_uint32, ctypes.c_uint32,
                                     ctypes.c_void_p, ctypes.c_uint32, ctypes.c_uint32, ctypes.c_void_p]
    GENERIC_READ_WRITE = 0x80000000 | 0x40000000
    OPEN_EXISTING = 3
    INVALID_HANDLE_VALUE = ctypes.c_void_p(-1).value
    handle = kernel32.CreateFileW(str(target), GENERIC_READ_WRITE, 0, None, OPEN_EXISTING, 0x80, None)
    assert handle != INVALID_HANDLE_VALUE, ctypes.get_last_error()
    try:
        proc, data = py_script("cad_bridge.py", "convert", "--in", src, "--out", target)
    finally:
        kernel32.CloseHandle(ctypes.c_void_p(handle))
    assert data is not None, proc.stderr[-1000:]
    assert proc.returncode == 1
    assert data["ok"] is False
    assert data.get("error_code") == "TARGET_LOCKED", data
    assert target.is_file() and target.read_bytes() == b"AC1032 locked target placeholder"
    variants = [v["path"] for v in data.get("old_variants", [])]
    names = {Path(v).name for v in variants}
    assert "beam_plan_old.dwg" in names and "beam_plan_v2_最终版.dwg" in names, names
    assert "another_plan.dwg" not in names
    for v in data["old_variants"]:
        assert v["size_bytes"] > 0 and v["modified"]
    assert "TARGET_LOCKED" in json.dumps(data, ensure_ascii=False) or "占用" in data.get("error", "")
    assert data.get("hint")
