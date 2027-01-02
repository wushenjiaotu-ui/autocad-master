#!/usr/bin/env python3
"""cad_bridge.py — High-precision deterministic CAD bridge for AutoCAD 2018+ & ezdxf (v4.1).

Subcommands:
  new-gb           Create a GB/T standard DXF template (mech or arch/structural layers, CJK typeface metadata, border, title block)
  inspect          Deep non-invasive audit of DXF/DWG: recursive INSERT expansion, broken *D* dimension blocks,
                   TTF 1.40x calibrated text collisions, HATCH/penetration checks, text_out_of_frame, non-Windows fonts,
                   member clearance gate, engineering lint, audit_grade/blind-spot disclosure, and helper routing hints
  batch-inspect    Run compact summary inspection across multiple DXF/DWG files with optional full-log dump
  crop             Export vector (DXF/DWG), raster (PNG/JPG), or DXF-mapped official PNG/PDF (--source-image/--source-pdf)
                   crops with SHA-256 binding, cropped_text_warning, and visual_review_manifest.json registration
  verify-review    Validate visual_review_manifest.json (with optional --checklist and --strict-blind anti-whitewash gate)
  verify-checklist Validate v4.1 deliverable_checklist.json evidence, waiver, and scale-deviation gates
  sheet-budget     Pre-check physical sheet capacity (area + 2D shelf packing) and split-sheet recommendation
  convert          Convert DXF <-> DWG using native AutoCAD accoreconsole.exe with TARGET_LOCKED pre-check
  plot-pdf         Plot DXF/DWG to true vector PDF via native AutoCAD -PLOT (and optional PNG via pymupdf)
  run-scr          Execute a .scr (or AutoLISP-calling) script on a DWG/DXF inside accoreconsole.exe
  render           Render Model or Paper Space layout of DXF/DWG to crisp PNG preview (CleanCJKBackend, optional crop_box)
"""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
import glob
import hashlib
import json
import math
import os
import re
import shutil
import subprocess
import sys
import tempfile
from collections import Counter
from pathlib import Path
from typing import Any

import ezdxf
from ezdxf import units
from ezdxf.addons.drawing import Frontend, RenderContext
from ezdxf.addons.drawing.matplotlib import MatplotlibBackend, to_matplotlib_path
from ezdxf.path import make_path
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib import font_manager
from matplotlib.patches import PathPatch
from shapely.geometry import LineString, Point, Polygon, box as shapely_box
from shapely.strtree import STRtree

_SCRIPTS_DIR = Path(__file__).resolve().parent
if str(_SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(_SCRIPTS_DIR))

from checklist_guard import check_checklist, verify_visual_manifest
from dxf_deep_audit import (
    approx_text_box_calibrated,
    build_style_font_map,
    check_broken_dimension_blocks,
    check_hatch_and_penetration,
    check_non_windows_fonts,
    check_text_out_of_frame,
    detect_inner_frame_bbox,
    iter_expanded_entities,
    scan_engineering_lint_v41,
)

KIT_ROOT = Path(__file__).resolve().parent.parent
CONFIG_PATH = KIT_ROOT / "env_config.json"

# AutoCAD DWG To PDF.pc3 ISO full-bleed paper names (zh-CN uses "毫米", en-US uses "mm")
PDF_PAPER_NAMES: dict[str, tuple[str, str]] = {
    "A4L": ("ISO full bleed A4 (297.00 x 210.00 毫米)", "L"),
    "A4P": ("ISO full bleed A4 (210.00 x 297.00 毫米)", "P"),
    "A3L": ("ISO full bleed A3 (420.00 x 297.00 毫米)", "L"),
    "A2L": ("ISO full bleed A2 (594.00 x 420.00 毫米)", "L"),
    "A1L": ("ISO full bleed A1 (841.00 x 594.00 毫米)", "L"),
}

PDF_PAPER_NAMES_EN: dict[str, tuple[str, str]] = {
    "A4L": ("ISO full bleed A4 (297.00 x 210.00 MM)", "L"),
    "A4P": ("ISO full bleed A4 (210.00 x 297.00 MM)", "P"),
    "A3L": ("ISO full bleed A3 (420.00 x 297.00 MM)", "L"),
    "A2L": ("ISO full bleed A2 (594.00 x 420.00 MM)", "L"),
    "A1L": ("ISO full bleed A1 (841.00 x 594.00 MM)", "L"),
}

SHEETS: dict[str, tuple[float, float, float, float]] = {
    # code: (width, height, left_margin_a, other_margin_c)
    "A4L": (297.0, 210.0, 25.0, 5.0),
    "A4P": (210.0, 297.0, 25.0, 5.0),
    "A3L": (420.0, 297.0, 25.0, 5.0),
    "A2L": (594.0, 420.0, 25.0, 10.0),
    "A1L": (841.0, 594.0, 25.0, 10.0),
}

# GB/T 17450 / 4457.4 mechanical preset
GB_LAYERS_MECH: list[tuple[str, int, str, int]] = [
    ("粗实线", 7, "CONTINUOUS", 50),
    ("细实线", 4, "CONTINUOUS", 25),
    ("虚线", 2, "HIDDEN", 25),
    ("中心线", 1, "CENTER", 18),
    ("双点画线", 6, "PHANTOM", 18),
    ("剖面线", 8, "CONTINUOUS", 18),
    ("尺寸标注", 3, "CONTINUOUS", 25),
    ("文字", 7, "CONTINUOUS", 25),
    ("图框标题栏", 7, "CONTINUOUS", 50),
]

# GB/T 50001 / 50105 architectural & structural drafting preset
GB_LAYERS_STRUCT: list[tuple[str, int, str, int]] = [
    ("轴线", 1, "CENTER", 13),
    ("结构轮廓_粗", 7, "CONTINUOUS", 50),
    ("结构轮廓_中", 4, "CONTINUOUS", 35),
    ("结构细线", 8, "CONTINUOUS", 18),
    ("虚线_不可见", 2, "HIDDEN", 25),
    ("主筋_粗", 1, "CONTINUOUS", 70),
    ("箍筋_分布筋", 6, "CONTINUOUS", 35),
    ("焊缝_符号", 5, "CONTINUOUS", 25),
    ("剖面填充", 8, "CONTINUOUS", 13),
    ("尺寸标注", 3, "CONTINUOUS", 18),
    ("文字说明", 7, "CONTINUOUS", 18),
    ("图框标题栏", 7, "CONTINUOUS", 50),
    ("视口_不打印", 9, "CONTINUOUS", 9),
]

VERSION_MAP = {
    "2018": "2018",
    "2013": "2013",
    "2010": "2010",
    "2007": "2007",
    "2004": "2004",
    "2000": "2000",
}


def _get_temp_root() -> Path:
    raw = os.environ.get("CAD_TMP_DIR", "").strip()
    tmp_root = Path(raw) if raw else (Path(tempfile.gettempdir()) / "autocad-master-tmp")
    tmp_root.mkdir(parents=True, exist_ok=True)
    return tmp_root


def _scan_registry_accore() -> list[Path]:
    found: list[Path] = []
    try:
        import winreg
    except ImportError:
        return found
    for hkey in (winreg.HKEY_LOCAL_MACHINE, winreg.HKEY_CURRENT_USER):
        try:
            with winreg.OpenKey(hkey, r"SOFTWARE\Autodesk\AutoCAD") as k:
                i = 0
                while True:
                    try:
                        ver = winreg.EnumKey(k, i)
                        i += 1
                    except OSError:
                        break
                    try:
                        with winreg.OpenKey(k, ver) as vk:
                            for val_name in ("AcadLocation", "InstallLocation", "Location"):
                                try:
                                    loc, _ = winreg.QueryValueEx(vk, val_name)
                                    cand = Path(str(loc)) / "accoreconsole.exe"
                                    if cand.is_file():
                                        found.append(cand)
                                except OSError:
                                    pass
                            j = 0
                            while True:
                                try:
                                    sub = winreg.EnumKey(vk, j)
                                    j += 1
                                except OSError:
                                    break
                                try:
                                    with winreg.OpenKey(vk, sub) as lk:
                                        for val_name in ("AcadLocation", "InstallLocation", "Location"):
                                            try:
                                                loc, _ = winreg.QueryValueEx(lk, val_name)
                                                cand = Path(str(loc)) / "accoreconsole.exe"
                                                if cand.is_file():
                                                    found.append(cand)
                                            except OSError:
                                                pass
                                except OSError:
                                    pass
                    except OSError:
                        pass
        except OSError:
            pass
    return found


def _find_accore(explicit: str | None = None) -> Path:
    if explicit:
        p = Path(explicit)
        if p.is_file():
            return p
        raise FileNotFoundError(f"accoreconsole.exe not found at: {p}")

    # 1. env_config.json written by scripts/check_env.py
    if CONFIG_PATH.is_file():
        try:
            cfg = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
            cfg_p = cfg.get("accoreconsole_path", "")
            if cfg_p and Path(cfg_p).is_file():
                return Path(cfg_p)
        except Exception:
            pass

    # 2. AUTOCAD_CORE_CONSOLE / ACCORE_PATH environment variables
    for var in ("AUTOCAD_CORE_CONSOLE", "ACCORE_PATH"):
        env_p = os.environ.get(var)
        if env_p and Path(env_p).is_file():
            return Path(env_p)

    # 3. System PATH
    found = shutil.which("accoreconsole.exe") or shutil.which("accoreconsole")
    if found:
        return Path(found)

    # 4. Windows Registry (AutoCAD 2016~2026, including AutoCAD 2018 R22.0)
    reg_hits = _scan_registry_accore()
    if reg_hits:
        return reg_hits[0]

    # 5. Common Windows installation paths across drives C:~F:
    years = ["2018", "2019", "2020", "2021", "2022", "2023", "2024", "2025", "2026", "2017", "2016"]
    for drv in ("C:", "D:", "E:", "F:"):
        if not Path(drv + "\\").exists():
            continue
        for y in years:
            for rel in (
                f"Program Files\\Autodesk\\AutoCAD {y}\\accoreconsole.exe",
                f"Autodesk\\AutoCAD {y}\\accoreconsole.exe",
                f"CAD{y}\\AutoCAD {y}\\accoreconsole.exe",
                f"AutoCAD {y}\\accoreconsole.exe",
            ):
                cand = Path(f"{drv}\\{rel}")
                if cand.is_file():
                    return cand

    raise FileNotFoundError(
        "AutoCAD accoreconsole.exe not found. Run `scripts/check_env.py --write-config`, "
        "set env ACCORE_PATH, or pass `--accore <path-to-accoreconsole.exe>`."
    )


def _decode_console(data: bytes) -> str:
    if not data:
        return ""
    if b"\x00" in data[:200]:
        try:
            return data.decode("utf-16-le", errors="replace").replace("\x00", "")
        except Exception:
            pass
    for enc in ("utf-8", "gbk", "cp936", "latin-1"):
        try:
            return data.decode(enc)
        except Exception:
            continue
    return data.decode("utf-8", errors="replace")


def _run_accore_script(input_file: Path, script_text: str, *, accore: Path, timeout: int = 90) -> dict[str, Any]:
    tmp_root = _get_temp_root()
    with tempfile.TemporaryDirectory(dir=str(tmp_root)) as td:
        scr_path = Path(td) / "job.scr"
        encoded = script_text.replace("\r\n", "\n").replace("\n", "\r\n")
        try:
            raw_bytes = encoded.encode("gbk")
        except UnicodeEncodeError:
            raw_bytes = encoded.encode("utf-8")
        scr_path.write_bytes(raw_bytes)

        cmd = [str(accore), "/i", str(input_file), "/s", str(scr_path)]
        env = dict(os.environ)
        env["TEMP"] = str(tmp_root)
        env["TMP"] = str(tmp_root)
        proc = subprocess.run(cmd, capture_output=True, timeout=timeout, env=env)
        stdout_txt = _decode_console(proc.stdout)
        stderr_txt = _decode_console(proc.stderr)
        return {
            "returncode": proc.returncode,
            "cmd": cmd,
            "stdout_tail": "\n".join(stdout_txt.splitlines()[-30:]),
            "stderr_tail": "\n".join(stderr_txt.splitlines()[-20:]),
        }


def _is_windows_target_locked(path: Path) -> bool:
    """Return True when an existing Windows file cannot be opened exclusively (sharing/lock violation)."""
    if os.name != "nt" or not path.exists():
        return False
    import ctypes

    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.CreateFileW.restype = ctypes.c_void_p
    kernel32.CreateFileW.argtypes = [
        ctypes.c_wchar_p, ctypes.c_uint32, ctypes.c_uint32,
        ctypes.c_void_p, ctypes.c_uint32, ctypes.c_uint32, ctypes.c_void_p,
    ]
    kernel32.CloseHandle.argtypes = [ctypes.c_void_p]
    GENERIC_READ_WRITE = 0x80000000 | 0x40000000
    OPEN_EXISTING = 3
    FILE_ATTRIBUTE_NORMAL = 0x80
    INVALID_HANDLE_VALUE = ctypes.c_void_p(-1).value
    handle = kernel32.CreateFileW(
        str(path), GENERIC_READ_WRITE, 0, None, OPEN_EXISTING, FILE_ATTRIBUTE_NORMAL, None,
    )
    if handle == INVALID_HANDLE_VALUE:
        err = ctypes.get_last_error()
        return err in (32, 33)
    kernel32.CloseHandle(ctypes.c_void_p(handle))
    return False


def _old_variants_for_target(out_path: Path) -> list[dict[str, Any]]:
    """List older/alternate outputs sitting next to the target (same stem prefix + suffix)."""
    variants: list[dict[str, Any]] = []
    parent = out_path.parent
    if not parent.is_dir():
        return variants
    stem = out_path.stem
    suffix = out_path.suffix.lower()
    for f in parent.iterdir():
        try:
            if not f.is_file() or f.name == out_path.name:
                continue
            if f.suffix.lower() != suffix or not f.name.startswith(stem):
                continue
            rest = f.name[len(stem):]
            if not rest or rest[0] not in "_- .(（vV":
                continue
            st = f.stat()
            variants.append({
                "path": str(f.resolve()),
                "size_bytes": int(st.st_size),
                "modified": datetime.fromtimestamp(st.st_mtime, timezone.utc).isoformat(),
            })
        except OSError:
            continue
    variants.sort(key=lambda v: v["modified"], reverse=True)
    return variants


def _target_locked_result(out_path: Path) -> dict[str, Any]:
    return {
        "ok": False,
        "error_code": "TARGET_LOCKED",
        "error": f"目标文件被占用（TARGET_LOCKED）：{out_path}；请先关闭占用它的程序或改用其他输出名。",
        "target": str(out_path),
        "old_variants": _old_variants_for_target(out_path),
        "hint": "请在 AutoCAD 或文件预览程序中关闭该文件后重试；本次未删除、未覆盖被占用的目标文件。建议将历史版本移入独立归档目录以防误发。",
    }


def _convert_file(in_path: Path, out_path: Path, *, version: str = "2018", accore: Path | None = None) -> dict[str, Any]:
    in_path = in_path.resolve()
    out_path = out_path.resolve()
    if not in_path.is_file():
        raise FileNotFoundError(f"Input file not found: {in_path}")
    out_path.parent.mkdir(parents=True, exist_ok=True)
    if out_path.exists():
        if _is_windows_target_locked(out_path):
            return _target_locked_result(out_path)
        try:
            out_path.unlink()
        except PermissionError:
            if _is_windows_target_locked(out_path):
                return _target_locked_result(out_path)
            raise

    accore_bin = _find_accore(str(accore) if accore else None)
    ext = out_path.suffix.lower()
    ver = VERSION_MAP.get(str(version), "2018")
    out_str = str(out_path)

    if ext == ".dwg":
        scr = f"_FILEDIA 0\n_SAVEAS {ver}\n\"{out_str}\"\n_QUIT Y\n"
    elif ext == ".dxf":
        scr = f"_FILEDIA 0\n_DXFOUT\n\"{out_str}\"\nV\n{ver}\n16\n_QUIT Y\n"
    else:
        raise ValueError(f"Unsupported output extension '{ext}' (use .dwg or .dxf)")

    res = _run_accore_script(in_path, scr, accore=accore_bin)
    ok = out_path.is_file() and out_path.stat().st_size > 0
    return {
        "ok": ok,
        "input": str(in_path),
        "output": str(out_path),
        "size_bytes": out_path.stat().st_size if ok else 0,
        "version": ver,
        **res,
    }


def _ensure_linetypes(doc: ezdxf.document.Drawing) -> None:
    patterns = {
        "HIDDEN": ("Hidden _ _ _ _", [6.0, 4.0, -2.0]),
        "CENTER": ("Center ____ _ ____ _", [16.0, 10.0, -2.0, 2.0, -2.0]),
        "PHANTOM": ("Phantom ______ _ _", [22.0, 12.0, -2.0, 2.0, -2.0, 2.0, -2.0]),
    }
    for name, (desc, pat) in patterns.items():
        if name not in doc.linetypes:
            doc.linetypes.add(name=name, pattern=pat, description=desc)


def _configure_cjk_style(doc: ezdxf.document.Drawing, style_name: str, font_file: str = "simsun.ttc") -> None:
    """Create/update a TrueType CJK text style with explicit extended font family metadata for native AutoCAD."""
    style = doc.styles.get(style_name) if style_name in doc.styles else doc.styles.new(style_name)
    style.dxf.font = font_file
    style.dxf.bigfont = ""
    candidates = [
        Path(r"C:\Windows\Fonts") / font_file,
        Path(r"C:\Windows\Fonts\simsun.ttc"),
        Path(r"C:\Windows\Fonts\msyh.ttc"),
        Path(r"C:\Windows\Fonts\simhei.ttf"),
    ]
    font_path = next((p for p in candidates if p.is_file()), None)
    if font_path is not None:
        style.dxf.font = font_path.name
        try:
            from fontTools.ttLib import TTFont
            with TTFont(str(font_path), fontNumber=0) as face:
                family = face["name"].getDebugName(1)
            if family:
                style.set_extended_font_data(family)
        except Exception:
            pass


def create_gb_doc(
    *,
    sheet: str = "A4L",
    std: str = "mech",
    scale: float = 1.0,
    title: str = "未命名工程图",
    dwg_no: str = "GB-001",
    material: str = "-",
    designer: str = "AutoCAD Master",
    date_str: str = "2026-12-28",
) -> tuple[ezdxf.document.Drawing, dict[str, Any]]:
    sheet_key = sheet.upper()
    if sheet_key not in SHEETS:
        raise ValueError(f"Unknown sheet '{sheet_key}'. Choose from: {', '.join(SHEETS)}")

    doc = ezdxf.new("R2018", setup=False)
    doc.units = units.MM
    doc.header["$INSUNITS"] = 4  # mm
    doc.header["$MEASUREMENT"] = 1  # metric
    doc.header["$LTSCALE"] = scale
    _ensure_linetypes(doc)

    layers = GB_LAYERS_STRUCT if std == "struct" else GB_LAYERS_MECH
    for name, color, lt, lw in layers:
        if name not in doc.layers:
            lyr = doc.layers.add(name=name, color=color, linetype=lt, lineweight=lw)
            if name == "视口_不打印":
                lyr.dxf.plot = 0

    _configure_cjk_style(doc, "GB_TEXT", "simsun.ttc")
    if "GB_DIM" not in doc.dimstyles:
        doc.dimstyles.new(
            "GB_DIM",
            dxfattribs={
                "dimtxt": 3.5 * scale,
                "dimasz": 2.5 * scale,
                "dimexe": 2.0 * scale,
                "dimexo": 1.0 * scale,
                "dimgap": 0.8 * scale,
                "dimtad": 1,
                "dimtih": 0,
                "dimtoh": 0,
                "dimdec": 0 if std == "struct" else 2,
                "dimzin": 8,
                "dimtxsty": "GB_TEXT",
                "dimclrd": 3,
                "dimclre": 3,
                "dimclrt": 7,
            },
        )

    w_raw, h_raw, a_raw, c_raw = SHEETS[sheet_key]
    W, H, A, C = w_raw * scale, h_raw * scale, a_raw * scale, c_raw * scale
    msp = doc.modelspace()

    thin_lyr = "结构细线" if std == "struct" else "细实线"
    txt_lyr = "文字说明" if std == "struct" else "文字"

    msp.add_lwpolyline([(0, 0), (W, 0), (W, H), (0, H)], close=True, dxfattribs={"layer": thin_lyr})
    fx0, fy0, fx1, fy1 = A, C, W - C, H - C
    msp.add_lwpolyline([(fx0, fy0), (fx1, fy0), (fx1, fy1), (fx0, fy1)], close=True, dxfattribs={"layer": "图框标题栏", "lineweight": 70})

    tb_w = min(140.0 * scale, (fx1 - fx0) * 0.65)
    tb_h = 32.0 * scale
    tx0, ty0 = fx1 - tb_w, fy0
    tx1, ty1 = fx1, fy0 + tb_h
    msp.add_lwpolyline([(tx0, ty0), (tx1, ty0), (tx1, ty1), (tx0, ty1)], close=True, dxfattribs={"layer": "图框标题栏", "lineweight": 50})

    mid_x = tx0 + tb_w * 0.56
    r1 = ty0 + tb_h * 0.34
    r2 = ty0 + tb_h * 0.67
    msp.add_line((mid_x, ty0), (mid_x, ty1), dxfattribs={"layer": thin_lyr})
    msp.add_line((tx0, r1), (tx1, r1), dxfattribs={"layer": thin_lyr})
    msp.add_line((tx0, r2), (tx1, r2), dxfattribs={"layer": thin_lyr})
    col_x = tx0 + tb_w * 0.24
    msp.add_line((col_x, ty0), (col_x, r2), dxfattribs={"layer": thin_lyr})
    sub_x = mid_x + (tx1 - mid_x) * 0.45
    msp.add_line((sub_x, ty0), (sub_x, ty1), dxfattribs={"layer": thin_lyr})

    def _est_text_w(text: str, h: float) -> float:
        return sum(1.0 if ord(ch) > 127 else 0.58 for ch in (text or "")) * h

    def add_label(
        text: str,
        x0_cell: float,
        x1_cell: float,
        yc: float,
        h: float,
        pad: float | None = None,
    ) -> None:
        """Place centered text using explicit MIDDLE_LEFT coordinates for cross-viewer stability."""
        from ezdxf.enums import TextEntityAlignment

        cell_w = max(x1_cell - x0_cell, 1e-3)
        margin = (1.2 * scale) if pad is None else pad
        avail_w = max(cell_w - 2.0 * margin, cell_w * 0.5)
        est_w = _est_text_w(text, h)
        eff_h = h
        if est_w > avail_w and est_w > 1e-6:
            eff_h = max(h * (avail_w / est_w), 1.6 * scale)
            est_w = _est_text_w(text, eff_h)
        x_left = x0_cell + max(margin, (cell_w - est_w) / 2.0)
        t = msp.add_text(text, height=eff_h, dxfattribs={"layer": txt_lyr, "style": "GB_TEXT"})
        t.set_placement((x_left, yc), align=TextEntityAlignment.MIDDLE_LEFT)

    th_s = 2.6 * scale
    th_m = 3.5 * scale
    th_l = 4.5 * scale
    add_label(title, tx0, mid_x, (r2 + ty1) / 2, th_l)
    add_label("图号", tx0, col_x, (r1 + r2) / 2, th_s)
    add_label(dwg_no, col_x, mid_x, (r1 + r2) / 2, th_m)
    add_label("材料", tx0, col_x, (ty0 + r1) / 2, th_s)
    add_label(material, col_x, mid_x, (ty0 + r1) / 2, th_m)

    add_label("设计", mid_x, sub_x, (r2 + ty1) / 2, th_s)
    add_label(designer, sub_x, tx1, (r2 + ty1) / 2, th_s)
    add_label("比例", mid_x, sub_x, (r1 + r2) / 2, th_s)
    scale_label = f"1:{int(scale)}" if scale >= 1 and float(scale).is_integer() else f"{round(1 / scale, 2)}:1"
    add_label(scale_label, sub_x, tx1, (r1 + r2) / 2, th_m)
    add_label("日期", mid_x, sub_x, (ty0 + r1) / 2, th_s)
    add_label(date_str, sub_x, tx1, (ty0 + r1) / 2, th_s)

    meta = {
        "sheet": sheet_key,
        "std": std,
        "scale": scale,
        "paper_box": [0, 0, W, H],
        "frame_box": [fx0, fy0, fx1, fy1],
        "title_block_box": [tx0, ty0, tx1, ty1],
        "draw_zone_center": [(fx0 + fx1) / 2, (fy0 + tb_h + fy1) / 2],
        "draw_zone_box": [fx0, fy0 + tb_h, fx1, fy1],
    }
    return doc, meta


def _round_pt(pt: tuple[float, float], prec: int = 4) -> tuple[float, float]:
    return (round(float(pt[0]), prec), round(float(pt[1]), prec))


def _approx_text_box(
    entity: Any,
    style_font_map: dict[str, dict[str, Any]] | None = None,
) -> tuple[float, float, float, float] | None:
    """Calibrated axis-aligned bounding box estimator for TEXT/MTEXT/ATTRIB (TTF 1.40x / SHX 1.05x)."""
    return approx_text_box_calibrated(entity, style_font_map)


def _box_overlap(a: tuple[float, float, float, float], b: tuple[float, float, float, float], pad: float = 0.0) -> bool:
    return (a[0] + pad < b[2] - pad) and (a[2] - pad > b[0] + pad) and (a[1] + pad < b[3] - pad) and (a[3] - pad > b[1] + pad)


MAX_ENDPOINTS = 6000
MAX_TEXT_BOXES = 3000
MAX_COLLISION_LINES = 20000
MAX_COLLISION_CIRCLES = 5000

MEMBER_LAYER_KEYWORDS = (
    "结构轮廓", "构件轮廓", "构件边线", "构件外轮廓",
    "梁轮廓", "柱轮廓", "钢构件", "混凝土构件",
)
MEMBER_CLEARANCE_THRESHOLD_MM = 15.0

_LINT_PATTERNS: list[tuple[str, re.Pattern[str], str]] = [
    ("code_identifier", re.compile(r"\b(?:Mr_neg|Mr_pos|M_env|w_max)\b"), "代码变量名漏入图面，请改用国标工程符号（如 Mr / 弯矩包络 M / ωmax）"),
    ("english_engineering_leak", re.compile(r"\b(?:Beam|Node|Span|Draft)\b"), "英文工程词漏入中文施工图，请改用中文规范表达"),
    ("todo_placeholder", re.compile(r"\b(?:TODO|TBD|FIXME)\b|Unit\s*:\s*mm", re.IGNORECASE), "存在未清理占位符或英文单位说明"),
    ("draft_provenance", re.compile(r"旧稿|案例模板|暂填|待补|若干"), "存在草稿/偷懒占位词，正式图面应填实测/确切值"),
    ("standalone_omit", re.compile(r"(?:^|[\s:：,，;；(（])(?:略|从略|见略)(?:$|[\s,，;；)）。.])"), "存在孤立“略/从略”偷懒标注"),
    ("approx_symbol", re.compile(r"≈|约\s*\d"), "正式施工图出现估算符号（≈/约XX），请确认是否为精确值"),
    ("unicode_minus", re.compile(r"\u2212"), "含 Unicode 负号 U+2212（宋体下易渲染为方框），请改用 ASCII '-'"),
]


def _scan_engineering_lint(doc: ezdxf.document.Drawing) -> list[dict[str, Any]]:
    """Non-blocking scan for programming identifiers, draft words, and Unicode minus."""
    findings: list[dict[str, Any]] = []
    for ent in doc.entitydb.values():
        if not ent.is_alive or ent.dxftype() not in ("TEXT", "MTEXT", "ATTRIB"):
            continue
        val = (ent.plain_text() if ent.dxftype() == "MTEXT" else (ent.dxf.text or "")).strip()
        if not val:
            continue
        for rule, pat, hint in _LINT_PATTERNS:
            m = pat.search(val)
            if m:
                findings.append({
                    "rule": rule,
                    "handle": ent.dxf.handle,
                    "layer": ent.dxf.layer if ent.dxf.hasattr("layer") else "0",
                    "matched": m.group(0),
                    "sample": val[:40],
                    "hint": hint,
                })
                if len(findings) >= 40:
                    return findings
    return findings


def _is_bubble_label(
    txt: str,
    tb: tuple[float, float, float, float],
    cx: float,
    cy: float,
    r: float,
) -> bool:
    """Return True if a short label is intentionally centered inside an axis/detail circle."""
    clean = txt.strip()
    if not clean or len(clean) > 5:
        return False
    x0, y0, x1, y1 = tb
    tw, th = x1 - x0, y1 - y0
    if r < th * 0.45:
        return False
    dist = math.hypot((x0 + x1) / 2.0 - cx, (y0 + y1) / 2.0 - cy)
    return dist <= r * 0.48 and tw <= r * 2.25 and th <= r * 2.25


def _recommend_helpers_for_drawing(
    layer_counts: Counter[str],
    text_boxes: list[tuple[str, str, tuple[float, float, float, float]]],
    *,
    has_layout_issues: bool,
    has_broken_dims: bool,
) -> list[str]:
    """Scene-aware routing hints reminding callers which specialized helper scripts apply."""
    blob = " ".join(layer_counts.keys()) + " " + " ".join(t for _, t, _ in text_boxes[:200])
    low = blob.lower()
    hints: list[str] = []
    if any(k in blob for k in ("屋架", "角钢", "节点板", "焊缝", "加劲肋", "弦杆", "腹杆")) or any(
        k in low for k in ("q235", "q345", "q355", "gusset", "truss", "weld")
    ):
        hints.append("steel_truss_helper.py + gb50017_helper.py (钢屋架/钢结构节点构造硬断言与 GB 50017-2017 验算)")
    if any(k in blob for k in ("主筋", "箍筋", "弯起", "纵筋", "配筋", "楼盖", "次梁", "主梁")) or any(
        k in low for k in ("hrb400", "hpb300", "c30", "c35", "rebar")
    ):
        hints.append("gb50010_helper.py (混凝土配筋/弯起筋单源逐段同步与 GB 50010-2010(2015) 验算)")
    if has_layout_issues or has_broken_dims:
        hints.append("cad_layout_helper.py (CollisionAvoidPlacer 避让 / check_sheet_capacity 2D装箱 / ensure_dimension_geometry 修复 *D* 标注块)")
    hints.append("doc_table_qa.py + docx_math_helper.py (若交付 Word/PDF 计算说明书，必须执行 audit-docx + PDF 空白页/OMML 体检)")
    return hints


def inspect_drawing(
    in_path: Path,
    accore: Path | None = None,
    *,
    near_miss_tol: float = 0.5,
    dim_override_tol: float = 0.01,
    skip_text_overlap: bool = False,
    include_ascii_map: bool = False,
    summary_only: bool = False,
    scale: float | None = None,
    member_outlines: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    in_path = in_path.resolve()
    if not in_path.is_file():
        raise FileNotFoundError(f"File not found: {in_path}")

    converted_tmp = None
    dxf_path = in_path
    if in_path.suffix.lower() == ".dwg":
        tmp_dir = _get_temp_root()
        converted_tmp = tmp_dir / f"inspect_{in_path.stem}.dxf"
        conv = _convert_file(in_path, converted_tmp, version="2018", accore=accore)
        if not conv["ok"]:
            return {"ok": False, "error": "Failed to convert DWG to DXF via accoreconsole", "convert": conv}
        dxf_path = converted_tmp

    try:
        doc = ezdxf.readfile(str(dxf_path))
    finally:
        if converted_tmp and converted_tmp.exists():
            converted_tmp.unlink(missing_ok=True)

    # Must check broken *D* dimension blocks BEFORE doc.audit(), because ezdxf's
    # auditor silently deletes DIMENSION entities with missing geometry blocks as a "fix".
    dim_audit = check_broken_dimension_blocks(doc)
    broken_dimension_blocks: list[dict[str, Any]] = dim_audit["broken_dimension_blocks"]
    dim_text_boxes = dim_audit["dim_text_boxes"]

    auditor = doc.audit()
    msp = doc.modelspace()
    style_font_map = build_style_font_map(doc)
    insert_count = sum(1 for e in msp if e.dxftype() == "INSERT")
    expanded_entities = iter_expanded_entities(msp)

    entity_counts: Counter[str] = Counter()
    if insert_count > 0:
        entity_counts["INSERT"] = insert_count
    layer_counts: Counter[str] = Counter()
    zero_len: list[dict[str, Any]] = []
    seen_lines: dict[Any, str] = {}
    dup_lines: list[dict[str, Any]] = []
    unclosed_near: list[dict[str, Any]] = []
    self_intersections: list[dict[str, Any]] = []
    dim_override_mismatches: list[dict[str, Any]] = []
    formatted_dim_overrides: list[dict[str, Any]] = []
    text_issues: list[dict[str, Any]] = []
    endpoints: list[tuple[float, float, str, str]] = []
    text_boxes: list[tuple[str, str, tuple[float, float, float, float]]] = []
    collision_lines: list[tuple[str, str, LineString]] = []
    collision_circles: list[tuple[str, str, float, float, float]] = []
    member_candidates: list[tuple[str, str, Polygon]] = []
    skipped_checks: list[dict[str, Any]] = []
    blind_spot_notices: list[str] = []
    min_x, min_y = math.inf, math.inf
    max_x, max_y = -math.inf, -math.inf

    if member_outlines:
        for idx_mo, mo in enumerate(member_outlines):
            if not isinstance(mo, dict):
                continue
            pts_mo = mo.get("polygon") or mo.get("pts") or []
            if len(pts_mo) < 3:
                continue
            try:
                poly_mo = Polygon([(float(p[0]), float(p[1])) for p in pts_mo])
                if not poly_mo.is_valid:
                    poly_mo = poly_mo.buffer(0)
                if not poly_mo.is_empty and poly_mo.area > 1e-9:
                    member_candidates.append((
                        str(mo.get("handle") or mo.get("name") or f"meta_{idx_mo + 1}"),
                        str(mo.get("layer") or "结构轮廓_meta"),
                        poly_mo,
                    ))
            except Exception:
                continue

    def expand_pt(x: float, y: float) -> None:
        nonlocal min_x, min_y, max_x, max_y
        if math.isfinite(x) and math.isfinite(y):
            min_x = min(min_x, x)
            min_y = min(min_y, y)
            max_x = max(max_x, x)
            max_y = max(max_y, y)

    for e, _src in expanded_entities:
        dxftype = e.dxftype()
        handle = str(getattr(e.dxf, "handle", ""))
        entity_counts[dxftype] += 1
        layer = e.dxf.layer if e.dxf.hasattr("layer") else "0"
        layer_counts[layer] += 1

        if dxftype == "LINE":
            s = (float(e.dxf.start.x), float(e.dxf.start.y))
            t = (float(e.dxf.end.x), float(e.dxf.end.y))
            if not all(math.isfinite(v) for v in (*s, *t)):
                zero_len.append({"handle": handle, "layer": layer, "kind": "nonfinite"})
                continue
            expand_pt(*s)
            expand_pt(*t)
            dist = math.hypot(t[0] - s[0], t[1] - s[1])
            if dist < 1e-5:
                zero_len.append({"handle": handle, "layer": layer, "at": list(_round_pt(s))})
                continue
            p1, p2 = sorted([_round_pt(s, 4), _round_pt(t, 4)])
            key = (layer, p1, p2)
            if key in seen_lines:
                dup_lines.append({"handles": [seen_lines[key], handle], "layer": layer, "p1": list(p1), "p2": list(p2)})
            else:
                seen_lines[key] = handle
            if layer not in ("中心线", "轴线", "尺寸标注", "剖面线", "剖面填充"):
                endpoints.append((s[0], s[1], handle, layer))
                endpoints.append((t[0], t[1], handle, layer))
            if layer not in ("剖面线", "剖面填充", "视口_不打印"):
                collision_lines.append((handle, layer, LineString([s, t])))

        elif dxftype == "LWPOLYLINE":
            raw_pts = list(e.get_points("xyseb"))
            pts = [(float(p[0]), float(p[1])) for p in raw_pts]
            has_bulge = any(abs(float(p[4])) > 1e-9 for p in raw_pts)
            for px, py in pts:
                expand_pt(px, py)
            if len(pts) >= 3 and not e.closed:
                gap = math.hypot(pts[0][0] - pts[-1][0], pts[0][1] - pts[-1][1])
                if gap <= 0.05:
                    unclosed_near.append({"handle": handle, "layer": layer, "gap_mm": round(gap, 5), "start": list(_round_pt(pts[0]))})
            if len(pts) >= 2:
                if not has_bulge:
                    check_pts = pts + ([pts[0]] if e.closed else [])
                    cleaned = [check_pts[0]]
                    for p in check_pts[1:]:
                        if math.hypot(p[0] - cleaned[-1][0], p[1] - cleaned[-1][1]) > 1e-6:
                            cleaned.append(p)
                    if len(cleaned) >= 4 and not LineString(cleaned).is_simple:
                        self_intersections.append({"handle": handle, "layer": layer})
                    if len(cleaned) >= 2 and layer not in ("剖面线", "剖面填充", "视口_不打印"):
                        collision_lines.append((handle, layer, LineString(cleaned)))
                    flat_pts = cleaned
                else:
                    try:
                        pth = make_path(e)
                        flat_pts = [(float(v.x), float(v.y)) for v in pth.flattening(distance=0.05)]
                        if len(flat_pts) >= 2 and layer not in ("剖面线", "剖面填充", "视口_不打印"):
                            collision_lines.append((handle, layer, LineString(flat_pts)))
                    except Exception:
                        flat_pts = []
                if (
                    e.closed
                    and len(flat_pts) >= 4
                    and any(k in layer for k in MEMBER_LAYER_KEYWORDS)
                ):
                    try:
                        poly = Polygon(flat_pts)
                        if not poly.is_valid:
                            poly = poly.buffer(0)
                        if not poly.is_empty and poly.area > 1e-9:
                            member_candidates.append((handle, layer, poly))
                    except Exception:
                        pass

        elif dxftype in ("CIRCLE", "ARC"):
            cx, cy = float(e.dxf.center.x), float(e.dxf.center.y)
            r = float(e.dxf.radius)
            expand_pt(cx - r, cy - r)
            expand_pt(cx + r, cy + r)
            if r > 1e-6 and layer not in ("剖面线", "剖面填充", "视口_不打印"):
                if dxftype == "CIRCLE":
                    collision_circles.append((handle, layer, cx, cy, r))
                else:
                    a0 = math.radians(float(e.dxf.start_angle))
                    a1 = math.radians(float(e.dxf.end_angle))
                    if a1 <= a0:
                        a1 += 2.0 * math.pi
                    segs = max(6, int((a1 - a0) / (2.0 * math.pi) * 16))
                    arc_pts = [
                        (cx + r * math.cos(a0 + (a1 - a0) * k / segs), cy + r * math.sin(a0 + (a1 - a0) * k / segs))
                        for k in range(segs + 1)
                    ]
                    collision_lines.append((handle, layer, LineString(arc_pts)))

        elif dxftype == "DIMENSION":
            try:
                measured = e.get_measurement()
                override_raw = str(e.dxf.get("text", "")).strip()
                if override_raw not in ("", "<>"):
                    if isinstance(measured, (int, float)):
                        dim_ovr = e.override()
                        factor = float(dim_ovr.get("dimlfac", 1.0) or 1.0)
                        effective = abs(factor) if e.dimtype in (0, 1) and factor != 0 else 1.0
                        expected = measured * effective
                        try:
                            val = float(override_raw)
                            if abs(val - expected) > dim_override_tol:
                                dim_override_mismatches.append({
                                    "handle": handle,
                                    "layer": layer,
                                    "text_override": override_raw,
                                    "measured_effective": round(expected, 4),
                                    "dimlfac": factor,
                                })
                        except ValueError:
                            formatted_dim_overrides.append({
                                "handle": handle,
                                "text": override_raw,
                                "measured": round(float(measured), 3),
                            })
            except Exception as exc:
                formatted_dim_overrides.append({"handle": handle, "error": str(exc)})

        elif dxftype in ("TEXT", "MTEXT", "ATTRIB"):
            try:
                ins = e.dxf.insert
                expand_pt(float(ins.x), float(ins.y))
            except Exception:
                pass
            if not skip_text_overlap:
                tb = approx_text_box_calibrated(e, style_font_map)
                if tb is not None:
                    expand_pt(tb[0], tb[1])
                    expand_pt(tb[2], tb[3])
                    txt_val = e.plain_text() if dxftype == "MTEXT" else (e.dxf.text or "")
                    if txt_val.strip():
                        text_boxes.append((handle, txt_val.strip()[:24], tb))

    # Text style / glyph loss scan across entire entity DB (layouts + blocks)
    for ent in doc.entitydb.values():
        if not ent.is_alive or ent.dxftype() not in ("TEXT", "MTEXT", "ATTRIB", "ATTDEF"):
            continue
        val = ent.plain_text() if ent.dxftype() == "MTEXT" else (ent.dxf.text or "")
        if "\ufffd" in val or "??" in val:
            text_issues.append({"kind": "suspect_text_loss", "handle": ent.dxf.handle, "sample": val[:30]})
        if any("\u3400" <= ch <= "\u9fff" for ch in val):
            st_name = ent.dxf.style
            if st_name not in doc.styles:
                text_issues.append({"kind": "missing_text_style", "handle": ent.dxf.handle, "style": st_name})
            else:
                st = doc.styles.get(st_name)
                if st.dxf.font.lower().endswith((".ttf", ".ttc")) and not st.get_extended_font_data()[0]:
                    text_issues.append({"kind": "cjk_typeface_missing", "handle": ent.dxf.handle, "style": st_name})

    # Near-miss endpoint gaps using STRtree spatial index (between 1e-4 mm and near_miss_tol mm)
    near_miss_gaps: list[dict[str, Any]] = []
    if len(endpoints) > MAX_ENDPOINTS:
        skipped_checks.append({
            "check": "near_miss_gaps",
            "reason": "exceeded_limit",
            "count": len(endpoints),
            "limit": MAX_ENDPOINTS,
        })
    elif endpoints:
        pt_geoms = [Point(ep[0], ep[1]) for ep in endpoints]
        pt_tree = STRtree(pt_geoms)
        seen_gap_pairs: set[tuple[int, int]] = set()
        for i, (x1, y1, h1, l1) in enumerate(endpoints):
            qbox = shapely_box(x1 - near_miss_tol, y1 - near_miss_tol, x1 + near_miss_tol, y1 + near_miss_tol)
            for idx in pt_tree.query(qbox, predicate="intersects"):
                j = int(idx)
                if j <= i:
                    continue
                x2, y2, h2, l2 = endpoints[j]
                if h1 == h2:
                    continue
                pair = (i, j)
                if pair in seen_gap_pairs:
                    continue
                seen_gap_pairs.add(pair)
                d = math.hypot(x1 - x2, y1 - y2)
                if 1e-4 < d <= near_miss_tol:
                    near_miss_gaps.append({
                        "handles": [h1, h2],
                        "layers": [l1, l2],
                        "gap_mm": round(d, 5),
                        "at": list(_round_pt(((x1 + x2) / 2, (y1 + y2) / 2), 3)),
                    })
                    if len(near_miss_gaps) >= 30:
                        break
            if len(near_miss_gaps) >= 30:
                break

    # Approximate text bounding-box overlap check using STRtree
    text_overlaps: list[dict[str, Any]] = []
    if skip_text_overlap:
        skipped_checks.append({"check": "text_overlaps", "reason": "skipped_by_flag"})
    elif len(text_boxes) > MAX_TEXT_BOXES:
        skipped_checks.append({
            "check": "text_overlaps",
            "reason": "exceeded_limit",
            "count": len(text_boxes),
            "limit": MAX_TEXT_BOXES,
        })
    elif len(text_boxes) >= 2:
        tb_geoms = [shapely_box(*tb) for _, _, tb in text_boxes]
        tb_tree = STRtree(tb_geoms)
        for i, (h1, t1, b1) in enumerate(text_boxes):
            for idx in tb_tree.query(tb_geoms[i], predicate="intersects"):
                j = int(idx)
                if j <= i:
                    continue
                h2, t2, b2 = text_boxes[j]
                min_h = min(b1[3] - b1[1], b2[3] - b2[1])
                if _box_overlap(b1, b2, pad=min_h * 0.08):
                    text_overlaps.append({"handles": [h1, h2], "texts": [t1, t2]})
                    if len(text_overlaps) >= 30:
                        break
            if len(text_overlaps) >= 30:
                break

    # STRtree text-vs-line collision screening (v4.1 calibrated hard hits + near hits)
    text_line_collisions: list[dict[str, Any]] = []
    text_line_near_hits: list[dict[str, Any]] = []
    line_tree: STRtree | None = None
    if skip_text_overlap:
        skipped_checks.append({"check": "text_line_collisions", "reason": "skipped_by_flag"})
    elif len(collision_lines) > MAX_COLLISION_LINES:
        skipped_checks.append({
            "check": "text_line_collisions",
            "reason": "exceeded_limit",
            "count": len(collision_lines),
            "limit": MAX_COLLISION_LINES,
        })
    elif len(text_boxes) > MAX_TEXT_BOXES:
        skipped_checks.append({
            "check": "text_line_collisions",
            "reason": "text_boxes_exceeded_limit",
            "count": len(text_boxes),
            "limit": MAX_TEXT_BOXES,
        })
    elif text_boxes and collision_lines:
        line_geoms = [ln for _, _, ln in collision_lines]
        line_tree = STRtree(line_geoms)
        hard_pairs: set[tuple[str, str]] = set()
        for h_txt, txt_val, (x0, y0, x1, y1) in text_boxes:
            tb_h = max(y1 - y0, 0.1)
            shrink = tb_h * 0.03
            if (x1 - x0) <= 2 * shrink or (y1 - y0) <= 2 * shrink:
                core = shapely_box(x0, y0, x1, y1)
            else:
                core = shapely_box(x0 + shrink, y0 + shrink, x1 - shrink, y1 - shrink)
            hit_idxs = line_tree.query(core, predicate="intersects")
            for idx in hit_idxs:
                hl, lyr, ln = collision_lines[int(idx)]
                inter = core.intersection(ln)
                if not inter.is_empty and getattr(inter, "length", 0.0) > tb_h * 0.10:
                    hard_pairs.add((h_txt, hl))
                    text_line_collisions.append({
                        "text_handle": h_txt,
                        "text": txt_val,
                        "line_handle": hl,
                        "line_layer": lyr,
                        "overlap_len": round(float(inter.length), 2),
                    })
                    if len(text_line_collisions) >= 40:
                        break
            if len(text_line_near_hits) < 40:
                near_margin = tb_h * 0.15
                raw_box = shapely_box(x0, y0, x1, y1)
                q_box = shapely_box(x0 - near_margin, y0 - near_margin, x1 + near_margin, y1 + near_margin)
                for idx in line_tree.query(q_box, predicate="intersects"):
                    hl, lyr, ln = collision_lines[int(idx)]
                    if (h_txt, hl) in hard_pairs:
                        continue
                    d_line = float(raw_box.distance(ln))
                    if d_line < near_margin:
                        text_line_near_hits.append({
                            "text_handle": h_txt,
                            "text": txt_val,
                            "line_handle": hl,
                            "line_layer": lyr,
                            "distance_mm": round(d_line, 3),
                        })
                        if len(text_line_near_hits) >= 40:
                            break
            if len(text_line_collisions) >= 40 and len(text_line_near_hits) >= 40:
                break

    # STRtree text-vs-circle collision screening (catches titles overlapping axis/detail bubbles)
    text_circle_collisions: list[dict[str, Any]] = []
    if skip_text_overlap:
        skipped_checks.append({"check": "text_circle_collisions", "reason": "skipped_by_flag"})
    elif len(collision_circles) > MAX_COLLISION_CIRCLES:
        skipped_checks.append({
            "check": "text_circle_collisions",
            "reason": "exceeded_limit",
            "count": len(collision_circles),
            "limit": MAX_COLLISION_CIRCLES,
        })
    elif len(text_boxes) > MAX_TEXT_BOXES:
        skipped_checks.append({
            "check": "text_circle_collisions",
            "reason": "text_boxes_exceeded_limit",
            "count": len(text_boxes),
            "limit": MAX_TEXT_BOXES,
        })
    elif text_boxes and collision_circles:
        circ_disks = [Point(cx, cy).buffer(r, quad_segs=16) for _, _, cx, cy, r in collision_circles]
        circ_tree = STRtree(circ_disks)
        for h_txt, txt_val, tb in text_boxes:
            x0, y0, x1, y1 = tb
            tb_h = max(y1 - y0, 0.1)
            shrink = tb_h * 0.08
            if (x1 - x0) <= 2 * shrink or (y1 - y0) <= 2 * shrink:
                core = shapely_box(x0, y0, x1, y1)
            else:
                core = shapely_box(x0 + shrink, y0 + shrink, x1 - shrink, y1 - shrink)
            for idx in circ_tree.query(core, predicate="intersects"):
                hc, lyr, cx, cy, r = collision_circles[int(idx)]
                disk = circ_disks[int(idx)]
                is_small_bubble = r <= max(tb_h * 3.5, 15.0)
                if is_small_bubble:
                    if _is_bubble_label(txt_val, tb, cx, cy, r):
                        continue
                    inter = core.intersection(disk)
                    if not inter.is_empty and getattr(inter, "area", 0.0) > tb_h * tb_h * 0.04:
                        text_circle_collisions.append({
                            "text_handle": h_txt,
                            "text": txt_val,
                            "circle_handle": hc,
                            "circle_layer": lyr,
                            "circle_center": [round(cx, 2), round(cy, 2)],
                            "circle_radius": round(r, 2),
                            "kind": "bubble_disk_overlap",
                        })
                else:
                    inter = core.intersection(disk.boundary)
                    if not inter.is_empty and getattr(inter, "length", 0.0) > tb_h * 0.18:
                        text_circle_collisions.append({
                            "text_handle": h_txt,
                            "text": txt_val,
                            "circle_handle": hc,
                            "circle_layer": lyr,
                            "circle_center": [round(cx, 2), round(cy, 2)],
                            "circle_radius": round(r, 2),
                            "kind": "circle_ring_crossing",
                        })
                if len(text_circle_collisions) >= 40:
                    break
            if len(text_circle_collisions) >= 40:
                break

    # Deep v4.1 audits: *D* dimension text collisions,
    # non-Windows fonts, text_out_of_frame, HATCH exclusion & steel-concrete penetration
    dimension_text_collisions: list[dict[str, Any]] = []
    if dim_text_boxes and collision_lines and not skip_text_overlap and len(collision_lines) <= MAX_COLLISION_LINES:
        if line_tree is None:
            line_tree = STRtree([ln for _, _, ln in collision_lines])
        for h_dim, txt_val, (x0, y0, x1, y1) in dim_text_boxes:
            tb_h = max(y1 - y0, 0.1)
            shrink = tb_h * 0.05
            core = (
                shapely_box(x0, y0, x1, y1)
                if (x1 - x0) <= 2 * shrink or (y1 - y0) <= 2 * shrink
                else shapely_box(x0 + shrink, y0 + shrink, x1 - shrink, y1 - shrink)
            )
            for idx in line_tree.query(core, predicate="intersects"):
                hl, lyr, ln = collision_lines[int(idx)]
                inter = core.intersection(ln)
                if not inter.is_empty and getattr(inter, "length", 0.0) > tb_h * 0.15:
                    dimension_text_collisions.append({
                        "dim_handle": h_dim,
                        "text": txt_val,
                        "line_handle": hl,
                        "line_layer": lyr,
                        "overlap_len": round(float(inter.length), 2),
                    })
                    if len(dimension_text_collisions) >= 30:
                        break
            if len(dimension_text_collisions) >= 30:
                break

    non_windows_fonts = check_non_windows_fonts(doc)
    frame_bbox = detect_inner_frame_bbox(doc, expanded_entities)
    text_out_of_frame = check_text_out_of_frame(text_boxes, frame_bbox) if not skip_text_overlap else []

    sheet_area = ((max_x - min_x) * (max_y - min_y)) if (math.isfinite(min_x) and max_x > min_x and max_y > min_y) else 0.0
    hatch_audit = check_hatch_and_penetration(expanded_entities, text_boxes, collision_lines, sheet_area)
    text_hatch_collisions = hatch_audit["text_hatch_collisions"]
    steel_concrete_penetrations = hatch_audit["steel_concrete_penetrations"]

    # Merge legacy engineering lint + v4.1 expanded lint without duplicating identical hits
    engineering_lint = _scan_engineering_lint(doc)
    seen_lint = {(str(item.get("handle", "")), str(item.get("matched", ""))) for item in engineering_lint}
    for v41_item in scan_engineering_lint_v41(doc, expanded_entities, style_font_map):
        norm_rule = str(v41_item.get("kind", "v41_lint"))
        norm_match = str(v41_item.get("match", v41_item.get("category", "")))
        norm_hdl = str(v41_item.get("handle", v41_item.get("text_handle", "")))
        key_l = (norm_hdl, norm_match)
        if key_l in seen_lint and norm_match:
            continue
        seen_lint.add(key_l)
        merged_item = dict(v41_item)
        merged_item.setdefault("rule", norm_rule)
        merged_item.setdefault("matched", norm_match)
        engineering_lint.append(merged_item)

    # Structural member clearance gate (v4.1, with optional --scale denominator conversion)
    effective_clearance_threshold = (
        round(MEMBER_CLEARANCE_THRESHOLD_MM / float(scale), 4)
        if (scale is not None and float(scale) > 0)
        else MEMBER_CLEARANCE_THRESHOLD_MM
    )
    member_clearance_violations: list[dict[str, Any]] = []
    member_clearance_checked = len(member_candidates) >= 2
    if member_clearance_checked:
        by_layer: dict[str, list[tuple[str, Polygon]]] = {}
        for h_m, lyr_m, poly_m in member_candidates:
            by_layer.setdefault(lyr_m, []).append((h_m, poly_m))
        for lyr_m, items in by_layer.items():
            if len(items) < 2:
                continue
            geoms = [p for _, p in items]
            mtree = STRtree(geoms)
            for i, (ha, pa) in enumerate(items):
                try:
                    near_idx = mtree.query(pa, predicate="dwithin", distance=effective_clearance_threshold)
                except Exception:
                    near_idx = [j for j in range(i + 1, len(items)) if pa.distance(items[j][1]) < effective_clearance_threshold]
                for j in near_idx:
                    j = int(j)
                    if j <= i:
                        continue
                    hb, pb = items[j]
                    dist = float(pa.distance(pb))
                    if dist < effective_clearance_threshold:
                        member_clearance_violations.append({
                            "clearance_mm": round(dist, 3),
                            "threshold_mm": effective_clearance_threshold,
                            "layer_a": lyr_m,
                            "layer_b": lyr_m,
                            "handle_a": ha,
                            "handle_b": hb,
                            "overlap": bool(dist <= 1e-9),
                        })
        member_clearance_violations.sort(key=lambda v: (v["clearance_mm"], v["handle_a"], v["handle_b"]))
    member_clearance_ok: bool | None = (len(member_clearance_violations) == 0) if member_clearance_checked else None

    # Explicit blind-spot disclosure so callers never mistake no-op checks for verified pass
    dim_count = max(int(entity_counts.get("DIMENSION", 0)), int(dim_audit.get("total_dimensions", 0)))
    if dim_count == 0:
        blind_spot_notices.append(
            "Native DIMENSION entity count is 0 (likely self-drawn LINE+TEXT dimensions); "
            "dimension_override_mismatches did not validate displayed dimension values."
        )
    if skipped_checks:
        names = ", ".join(s["check"] for s in skipped_checks)
        blind_spot_notices.append(f"Skipped checks due to limits or flags: {names}.")
    if not member_clearance_checked:
        blind_spot_notices.append(
            "未执行构件净距核验：未识别到两个及以上同层闭合构件轮廓"
            "（结构轮廓_粗/结构轮廓_中 等图层）；member_clearance_ok 为 null，不代表净距合格。"
        )
    if frame_bbox is None:
        blind_spot_notices.append("未识别到闭合内图框，text_out_of_frame 未执行。")

    # Paper Space viewport scale report (critical for multi-scale A3 sheets: 1:600/1:100/1:50/1:20/1:10/1:5)
    viewport_scales: list[dict[str, Any]] = []
    for lyt in doc.layouts:
        if lyt.name.lower() == "model":
            continue
        for vp in lyt.query("VIEWPORT"):
            try:
                if vp.dxf.id == 1:
                    continue  # overall paperspace viewport
                ps_h = float(vp.dxf.height)
                ms_h = float(vp.dxf.view_height)
                ratio = (ps_h / ms_h) if ms_h > 0 else 0.0
                inv_scale = (1.0 / ratio) if ratio > 0 else None
                viewport_scales.append({
                    "layout": lyt.name,
                    "handle": vp.dxf.handle,
                    "scale_ratio": round(ratio, 6),
                    "nominal_scale": f"1:{round(inv_scale, 2)}" if inv_scale else "invalid",
                })
            except Exception:
                pass

    styles = [
        {"name": s.dxf.name, "font": s.dxf.font, "extended_family": s.get_extended_font_data()[0] or ""}
        for s in doc.styles
    ]
    bbox = None
    if math.isfinite(min_x):
        bbox = {
            "min": [round(min_x, 3), round(min_y, 3)],
            "max": [round(max_x, 3), round(max_y, 3)],
            "width": round(max_x - min_x, 3),
            "height": round(max_y - min_y, 3),
        }

    units_code = int(doc.header.get("$INSUNITS", 0))
    drawing_clean = (
        len(zero_len) == 0
        and len(dup_lines) == 0
        and len(unclosed_near) == 0
        and len(self_intersections) == 0
        and len(auditor.errors) == 0
        and len(text_out_of_frame) == 0
        and len(text_line_collisions) == 0
        and len(text_circle_collisions) == 0
        and len(text_overlaps) == 0
        and len(non_windows_fonts) == 0
    )
    structure_clean = (
        len(dim_override_mismatches) == 0
        and len(broken_dimension_blocks) == 0
        and (member_clearance_ok is not False)
        and len(steel_concrete_penetrations) == 0
    )
    all_clean = (
        len(zero_len) == 0
        and len(dup_lines) == 0
        and len(unclosed_near) == 0
        and len(self_intersections) == 0
        and len(dim_override_mismatches) == 0
        and len(auditor.errors) == 0
        and (member_clearance_ok is not False)
        and len(broken_dimension_blocks) == 0
        and len(text_out_of_frame) == 0
        and len(text_line_collisions) == 0
        and len(text_circle_collisions) == 0
        and len(steel_concrete_penetrations) == 0
    )
    has_blind_spots = (
        dim_count == 0
        or not member_clearance_checked
        or len(skipped_checks) > 0
    )
    if not all_clean:
        audit_grade = "FAIL"
        verified_complete = False
    elif has_blind_spots:
        audit_grade = "PARTIAL_PASS_WITH_BLIND_SPOTS"
        verified_complete = False
    else:
        audit_grade = "FULL_PASS"
        verified_complete = True

    warnings_count = (
        len(near_miss_gaps)
        + len(text_overlaps)
        + len(text_line_collisions)
        + len(text_line_near_hits)
        + len(text_circle_collisions)
        + len(dimension_text_collisions)
        + len(text_out_of_frame)
        + len(non_windows_fonts)
        + len(text_hatch_collisions)
        + len(steel_concrete_penetrations)
        + len(broken_dimension_blocks)
        + len(text_issues)
        + len(engineering_lint)
        + len(auditor.fixes)
        + len(member_clearance_violations)
    )

    check_stats = {
        "text_count": len(text_boxes),
        "line_count": len(collision_lines),
        "circle_count": len(collision_circles),
        "endpoint_count": len(endpoints),
        "dimension_count": dim_count,
        "expanded_insert_blocks": insert_count,
    }
    checked_scope = {
        "expanded_insert_blocks": insert_count,
        "dimension_checked": dim_count > 0,
        "broken_dimension_blocks_checked": True,
        "member_clearance_checked": member_clearance_checked,
        "member_clearance_threshold_mm": effective_clearance_threshold,
        "frame_bounds_checked": frame_bbox is not None,
        "hatch_checked": True,
        "text_collision_checked": not skip_text_overlap and not any(s["check"] == "text_line_collisions" for s in skipped_checks),
    }
    recommended_helpers = _recommend_helpers_for_drawing(
        layer_counts,
        text_boxes,
        has_layout_issues=bool(text_line_collisions or text_out_of_frame or text_overlaps),
        has_broken_dims=bool(broken_dimension_blocks),
    )

    result_dict: dict[str, Any] = {
        "ok": True,
        "file": str(in_path),
        "dxf_version": doc.dxfversion,
        "units_code": units_code,
        "units_mm_ok": units_code == 4,
        "total_entities": sum(entity_counts.values()),
        "entity_counts": dict(entity_counts.most_common()),
        "layer_counts": dict(layer_counts.most_common()),
        "check_stats": check_stats,
        "dimension_count": dim_count,
        "text_count": check_stats["text_count"],
        "line_count": check_stats["line_count"],
        "circle_count": check_stats["circle_count"],
        "member_clearance_violations": member_clearance_violations,
        "member_clearance_ok": member_clearance_ok,
        "member_clearance_checked": member_clearance_checked,
        "drawing_clean": drawing_clean,
        "structure_clean": structure_clean,
        "audit_grade": audit_grade,
        "verified_complete": verified_complete,
        "checked_scope": checked_scope,
        "skipped_checks": skipped_checks,
        "blind_spot_notices": blind_spot_notices,
        "recommended_helpers": recommended_helpers,
        "text_styles": styles,
        "viewport_scales": viewport_scales,
        "bbox": bbox,
        "quality_gates": {
            "zero_length_lines": len(zero_len),
            "duplicate_lines": len(dup_lines),
            "unclosed_near_polylines": len(unclosed_near),
            "self_intersections": len(self_intersections),
            "dimension_override_mismatches": len(dim_override_mismatches),
            "broken_dimension_blocks": len(broken_dimension_blocks),
            "dimension_text_collisions": len(dimension_text_collisions),
            "dxf_audit_errors": len(auditor.errors),
            "dxf_audit_fixes": len(auditor.fixes),
            "near_miss_gaps": len(near_miss_gaps),
            "text_overlaps": len(text_overlaps),
            "text_line_collisions": len(text_line_collisions),
            "text_line_near_hits": len(text_line_near_hits),
            "text_circle_collisions": len(text_circle_collisions),
            "text_out_of_frame": len(text_out_of_frame),
            "non_windows_fonts": len(non_windows_fonts),
            "text_hatch_collisions": len(text_hatch_collisions),
            "steel_concrete_penetrations": len(steel_concrete_penetrations),
            "text_issues": len(text_issues),
            "engineering_lint": len(engineering_lint),
            "member_clearance_checked": member_clearance_checked,
            "member_clearance_threshold_mm": effective_clearance_threshold,
            "member_clearance_violations": member_clearance_violations,
            "member_clearance_ok": member_clearance_ok,
            "blind_spot_notices": blind_spot_notices,
            "dimension_count": dim_count,
            "text_count": check_stats["text_count"],
            "line_count": check_stats["line_count"],
            "circle_count": check_stats["circle_count"],
            "skipped_checks": len(skipped_checks),
            "drawing_clean": drawing_clean,
            "structure_clean": structure_clean,
            "all_clean": all_clean,
            "audit_grade": audit_grade,
            "verified_complete": verified_complete,
            "warnings_count": warnings_count,
        },
        "issues": {
            "zero_length_lines": zero_len[:10],
            "duplicate_lines": dup_lines[:10],
            "unclosed_near_polylines": unclosed_near[:10],
            "self_intersections": self_intersections[:10],
            "dimension_override_mismatches": dim_override_mismatches[:10],
            "broken_dimension_blocks": broken_dimension_blocks[:15],
            "dimension_text_collisions": dimension_text_collisions[:20],
            "formatted_dim_overrides": formatted_dim_overrides[:10],
            "dxf_audit_errors": [str(x) for x in auditor.errors[:10]],
            "dxf_audit_fixes": [str(x) for x in auditor.fixes[:10]],
            "near_miss_gaps": near_miss_gaps[:15],
            "text_overlaps": text_overlaps[:15],
            "text_line_collisions": text_line_collisions[:20],
            "text_line_near_hits": text_line_near_hits[:20],
            "text_circle_collisions": text_circle_collisions[:20],
            "text_out_of_frame": text_out_of_frame[:20],
            "non_windows_fonts": non_windows_fonts[:15],
            "text_hatch_collisions": text_hatch_collisions[:20],
            "steel_concrete_penetrations": steel_concrete_penetrations[:20],
            "text_issues": text_issues[:15],
            "engineering_lint": engineering_lint[:25],
            "member_clearance_violations": member_clearance_violations[:20],
        },
    }

    if include_ascii_map and bbox and bbox["width"] > 0 and bbox["height"] > 0:
        cols, rows = 60, 20
        bx0, by0 = bbox["min"]
        bw, bh = bbox["width"], bbox["height"]
        counts = [[0 for _ in range(cols)] for _ in range(rows)]
        tags = [[" " for _ in range(cols)] for _ in range(rows)]
        quad = {"top_left": 0, "top_right": 0, "bottom_left": 0, "bottom_right": 0}
        mid_x, mid_y = bx0 + bw / 2.0, by0 + bh / 2.0

        def _plot_pt(px: float, py: float, mark: str = ".") -> None:
            c = max(0, min(cols - 1, int((px - bx0) / bw * (cols - 1))))
            r = max(0, min(rows - 1, int((1.0 - (py - by0) / bh) * (rows - 1))))
            counts[r][c] += 1
            if mark == "!":
                tags[r][c] = "!"
            elif mark == "T" and tags[r][c] != "!":
                tags[r][c] = "T"
            elif tags[r][c] == " ":
                tags[r][c] = "."
            qkey = ("top_" if py >= mid_y else "bottom_") + ("right" if px >= mid_x else "left")
            quad[qkey] += 1

        for _, _, ln in collision_lines:
            coords = list(ln.coords)
            for k in range(len(coords) - 1):
                x1, y1 = coords[k]
                x2, y2 = coords[k + 1]
                steps = max(2, min(16, int(math.hypot(x2 - x1, y2 - y1) / max(bw, bh) * 40) + 1))
                for s in range(steps + 1):
                    t = s / steps
                    _plot_pt(x1 + (x2 - x1) * t, y1 + (y2 - y1) * t, ".")

        warn_handles = {item["text_handle"] for item in text_line_collisions}
        warn_handles.update(item["text_handle"] for item in text_circle_collisions)
        for item in text_overlaps:
            for h in item.get("handles", []):
                warn_handles.add(h)

        for h_txt, _, (tx0, ty0, tx1, ty1) in text_boxes:
            cx, cy = (tx0 + tx1) / 2.0, (ty0 + ty1) / 2.0
            _plot_pt(cx, cy, "!" if h_txt in warn_handles else "T")

        lines_ascii: list[str] = []
        for r in range(rows):
            row_chars = []
            for c in range(cols):
                if tags[r][c] in ("!", "T"):
                    row_chars.append(tags[r][c])
                elif counts[r][c] >= 4:
                    row_chars.append("#")
                elif counts[r][c] >= 1:
                    row_chars.append(".")
                else:
                    row_chars.append(" ")
            lines_ascii.append("|" + "".join(row_chars) + "|")

        result_dict["layout_summary"] = {
            "aspect_ratio_w_over_h": round(bw / bh, 3),
            "quadrant_sample_density": quad,
            "legend": "# dense geometry, . sparse geometry, T text label, ! text overlap/line collision",
        }
        result_dict["ascii_map"] = lines_ascii

    if summary_only:
        compact_issues = {k: v[:5] for k, v in result_dict["issues"].items() if v}
        compact: dict[str, Any] = {
            "ok": True,
            "file": result_dict["file"],
            "dxf_version": result_dict["dxf_version"],
            "units_mm_ok": result_dict["units_mm_ok"],
            "total_entities": result_dict["total_entities"],
            "check_stats": check_stats,
            "dimension_count": result_dict["dimension_count"],
            "text_count": result_dict["text_count"],
            "line_count": result_dict["line_count"],
            "circle_count": result_dict["circle_count"],
            "member_clearance_violations": member_clearance_violations,
            "member_clearance_ok": member_clearance_ok,
            "member_clearance_checked": member_clearance_checked,
            "drawing_clean": drawing_clean,
            "structure_clean": structure_clean,
            "audit_grade": audit_grade,
            "verified_complete": verified_complete,
            "checked_scope": checked_scope,
            "skipped_checks": skipped_checks,
            "blind_spot_notices": blind_spot_notices,
            "recommended_helpers": recommended_helpers,
            "quality_gates": result_dict["quality_gates"],
            "non_empty_issues": compact_issues,
        }
        return compact

    return result_dict


def _configure_cjk_matplotlib() -> None:
    candidates = ["SimSun", "Microsoft YaHei", "SimHei", "DengXian", "Segoe UI Symbol"]
    available = {f.name for f in font_manager.fontManager.ttflist}
    chosen = [c for c in candidates if c in available]
    if chosen:
        plt.rcParams["font.sans-serif"] = chosen + plt.rcParams.get("font.sans-serif", [])
    plt.rcParams["axes.unicode_minus"] = False


def render_drawing(
    in_path: Path,
    out_path: Path,
    *,
    dpi: int = 220,
    bg: str = "#FFFFFF",
    layout_name: str | None = None,
    accore: Path | None = None,
    crop_box: tuple[float, float, float, float] | None = None,
) -> dict[str, Any]:
    in_path = in_path.resolve()
    out_path = out_path.resolve()
    out_path.parent.mkdir(parents=True, exist_ok=True)

    converted_tmp = None
    dxf_path = in_path
    if in_path.suffix.lower() == ".dwg":
        tmp_dir = _get_temp_root()
        converted_tmp = tmp_dir / f"render_{in_path.stem}.dxf"
        conv = _convert_file(in_path, converted_tmp, version="2018", accore=accore)
        if not conv["ok"]:
            return {"ok": False, "error": "Failed to convert DWG to DXF via accoreconsole", "convert": conv}
        dxf_path = converted_tmp

    try:
        doc = ezdxf.readfile(str(dxf_path))
    finally:
        if converted_tmp and converted_tmp.exists():
            converted_tmp.unlink(missing_ok=True)

    target_layout = doc.layouts.get(layout_name) if layout_name else doc.modelspace()
    _configure_cjk_matplotlib()
    if crop_box is not None:
        cx0, cy0, cx1, cy1 = [float(v) for v in crop_box]
        if cx1 <= cx0 or cy1 <= cy0:
            raise ValueError(f"Invalid crop_box (expected x0<x1, y0<y1): {crop_box}")
        aspect = max(0.25, min(4.0, (cx1 - cx0) / (cy1 - cy0)))
        fig_w = 10.0 if aspect >= 1.0 else 10.0 * aspect
        fig_h = 10.0 / aspect if aspect >= 1.0 else 10.0
        fig = plt.figure(figsize=(fig_w, fig_h), dpi=dpi)
    else:
        fig = plt.figure(figsize=(11.69, 8.27), dpi=dpi)
    ax = fig.add_axes([0.02, 0.02, 0.96, 0.96])
    fig.patch.set_facecolor(bg)
    ax.set_facecolor(bg)

    from ezdxf.addons.drawing.config import Configuration, BackgroundPolicy, ColorPolicy
    is_light = bg.upper() in ("#FFFFFF", "#FFF", "WHITE")
    if is_light:
        cfg = Configuration(
            background_policy=BackgroundPolicy.WHITE,
            color_policy=ColorPolicy.COLOR,
            custom_bg_color="#FFFFFF",
            custom_fg_color="#000000",
            min_lineweight=0.22,
            lineweight_scaling=1.5,
        )
        color_map = {
            0: (0, 0, 0),
            7: (0, 0, 0),
            1: (200, 35, 35),
            2: (190, 125, 0),
            3: (0, 130, 50),
            4: (0, 115, 140),
            5: (25, 70, 190),
            6: (150, 30, 145),
            8: (120, 125, 135),
            9: (145, 150, 160),
        }
        for layer in doc.layers:
            if layer.color in color_map:
                layer.rgb = color_map[layer.color]
        for entity in target_layout:
            if entity.dxf.hasattr("color") and entity.dxf.color in color_map:
                entity.rgb = color_map[entity.dxf.color]
        for ds in doc.dimstyles:
            ds.dxf.dimclrt = 7
            ds.dxf.dimclrd = 3
            ds.dxf.dimclre = 3
        ctx = RenderContext(doc)
    else:
        cfg = Configuration(
            background_policy=BackgroundPolicy.CUSTOM,
            custom_bg_color=bg,
            color_policy=ColorPolicy.COLOR,
        )
        ctx = RenderContext(doc)

    class CleanCJKBackend(MatplotlibBackend):
        """Avoid detect_holes=True winding-order bug that fills CJK glyph & Ø interiors solid black."""

        def draw_filled_paths(self, paths, properties):
            try:
                patch = PathPatch(
                    to_matplotlib_path(paths, detect_holes=False),
                    color=properties.color,
                    linewidth=0,
                    fill=True,
                    zorder=self._get_z(),
                )
            except ValueError:
                pass
            else:
                self.ax.add_patch(patch)

    out = CleanCJKBackend(ax)
    Frontend(ctx, out, config=cfg).draw_layout(target_layout, finalize=True)
    ax.set_aspect("equal", adjustable="box")
    if crop_box is not None:
        ax.set_xlim(float(crop_box[0]), float(crop_box[2]))
        ax.set_ylim(float(crop_box[1]), float(crop_box[3]))
    ax.axis("off")
    fig.savefig(str(out_path), dpi=dpi, facecolor=bg, bbox_inches="tight", pad_inches=0.08)
    plt.close(fig)

    res_out: dict[str, Any] = {
        "ok": out_path.is_file(),
        "input": str(in_path),
        "layout": target_layout.name,
        "output": str(out_path),
        "size_bytes": out_path.stat().st_size if out_path.is_file() else 0,
        "dpi": dpi,
    }
    if crop_box is not None:
        res_out["crop_box"] = [float(v) for v in crop_box]
    return res_out


def plot_pdf_native(
    in_path: Path,
    out_pdf: Path,
    *,
    sheet: str = "A3L",
    layout: str = "Model",
    ctb: str = "monochrome.ctb",
    scale: str = "F",
    png_out: Path | None = None,
    dpi: int = 220,
    accore: Path | None = None,
) -> dict[str, Any]:
    """Plot a DXF/DWG to print-ready vector PDF via native AutoCAD accoreconsole -PLOT.
    Automatically tries zh-CN paper name first and falls back to en-US MM paper name if needed.
    """
    in_path = in_path.resolve()
    out_pdf = out_pdf.resolve()
    if not in_path.is_file():
        raise FileNotFoundError(f"Input file not found: {in_path}")
    out_pdf.parent.mkdir(parents=True, exist_ok=True)
    if out_pdf.exists():
        if _is_windows_target_locked(out_pdf):
            return _target_locked_result(out_pdf)
        try:
            out_pdf.unlink()
        except PermissionError:
            if _is_windows_target_locked(out_pdf):
                return _target_locked_result(out_pdf)
            raise

    accore_bin = _find_accore(str(accore) if accore else None)
    sheet_key = sheet.upper()
    candidates = [
        PDF_PAPER_NAMES.get(sheet_key, PDF_PAPER_NAMES["A3L"]),
        PDF_PAPER_NAMES_EN.get(sheet_key, PDF_PAPER_NAMES_EN["A3L"]),
    ]
    is_model = layout.lower() == "model"
    area = "E" if is_model else "L"
    pdf_str = str(out_pdf)

    res: dict[str, Any] = {}
    paper_name = candidates[0][0]
    ok = False
    for p_name, orient in candidates:
        paper_name = p_name
        if out_pdf.exists():
            out_pdf.unlink()
        if is_model:
            scr = "\n".join([
                "_FILEDIA 0",
                "_CMDDIA 0",
                "_-PLOT",
                "Y",
                layout,
                "DWG To PDF.pc3",
                paper_name,
                "M",
                orient,
                "N",
                area,
                scale,
                "C",
                "Y",
                ctb,
                "Y",
                "A",
                f'"{pdf_str}"',
                "N",
                "Y",
                "_QUIT Y",
                "",
            ])
        else:
            scr = "\n".join([
                "_FILEDIA 0",
                "_CMDDIA 0",
                "_-PLOT",
                "Y",
                layout,
                "DWG To PDF.pc3",
                paper_name,
                "M",
                orient,
                "N",
                area,
                scale,
                "0.00,0.00",
                "Y",
                ctb,
                "Y",
                "N",
                "N",
                "N",
                f'"{pdf_str}"',
                "N",
                "Y",
                "_QUIT Y",
                "",
            ])
        res = _run_accore_script(in_path, scr, accore=accore_bin, timeout=120)
        ok = out_pdf.is_file() and out_pdf.stat().st_size > 0
        if ok:
            break
    out_dict: dict[str, Any] = {
        "ok": ok,
        "input": str(in_path),
        "layout": layout,
        "sheet": sheet.upper(),
        "paper": paper_name,
        "ctb": ctb,
        "scale": scale,
        "output_pdf": str(out_pdf),
        "pdf_bytes": out_pdf.stat().st_size if ok else 0,
        **res,
    }

    if ok and png_out is not None:
        png_path = png_out.resolve()
        png_path.parent.mkdir(parents=True, exist_ok=True)
        try:
            import pymupdf
            with pymupdf.open(str(out_pdf)) as pdf_doc:
                page = pdf_doc[0]
                mat = pymupdf.Matrix(dpi / 72.0, dpi / 72.0)
                pix = page.get_pixmap(matrix=mat, alpha=False)
                pix.save(str(png_path))
                out_dict["output_png"] = str(png_path)
                out_dict["png_bytes"] = png_path.stat().st_size
                out_dict["png_size"] = [pix.width, pix.height]
                out_dict["pdf_page_count"] = pdf_doc.page_count
                out_dict["pdf_page_pt"] = [round(page.rect.width, 2), round(page.rect.height, 2)]
        except Exception as exc:
            out_dict["png_error"] = str(exc)

    return out_dict


_GENERIC_FACTS = {
    "ok", "pass", "passed", "good", "looks good", "no issue", "no issues", "lgtm", "clean",
    "通过", "无问题", "正常", "合格", "没问题", "已核对", "已检查", "已查看",
}


def register_visual_review_entries(
    manifest_path: Path,
    entries: list[dict[str, Any]],
) -> dict[str, Any]:
    """Create or update visual_review_manifest.json, resetting newly exported images to UNVERIFIED."""
    manifest_path = manifest_path.resolve()
    manifest_path.parent.mkdir(parents=True, exist_ok=True)
    now_iso = datetime.now(timezone.utc).isoformat(timespec="seconds")
    if manifest_path.is_file():
        try:
            data = json.loads(manifest_path.read_text(encoding="utf-8"))
        except Exception:
            data = {"schema_version": 1, "items": []}
    else:
        data = {"schema_version": 1, "items": []}

    items = data.get("items", [])
    by_img = {str(Path(it["image"]).resolve()): idx for idx, it in enumerate(items) if it.get("image")}

    for ent in entries:
        img_abs = str(Path(ent["image"]).resolve())
        rec = {
            "image": img_abs,
            "name": ent.get("name", Path(img_abs).stem),
            "source": str(ent.get("source", "")),
            "region": ent.get("region", ""),
            "kind": ent.get("kind", "cad_crop"),
            "image_sha256": ent.get("image_sha256", ""),
            "generated_at": ent.get("generated_at", now_iso),
            "crop_box": ent.get("crop_box"),
            "cropped_text_warning": ent.get("cropped_text_warning"),
            "source_script": str(ent.get("source_script", "")),
            "status": "UNVERIFIED",
            "visible_facts": "",
            "severity": "",
            "issues_found": [],
            "vision_error": "",
            "updated_at": now_iso,
        }
        if img_abs in by_img:
            items[by_img[img_abs]] = rec
        else:
            by_img[img_abs] = len(items)
            items.append(rec)

    data["schema_version"] = 1
    data["updated_at"] = now_iso
    data["items"] = items
    manifest_path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    return {"manifest": str(manifest_path), "total_items": len(items), "registered": len(entries)}


def _parse_box_spec(spec: str) -> dict[str, Any]:
    """Parse 'name:x0,y0,x1,y1' or 'x0,y0,x1,y1' into a crop box dict."""
    if ":" in spec:
        name, coords = spec.split(":", 1)
    else:
        name, coords = "crop", spec
    vals = [float(v.strip()) for v in coords.split(",")]
    if len(vals) != 4:
        raise ValueError(f"Expected 4 numbers x0,y0,x1,y1 in '{spec}'")
    return {"name": name.strip() or "crop", "box": vals}


def _cropped_text_warning(
    dxf_path: Path | None,
    crop_box: tuple[float, float, float, float],
    layout_name: str | None = None,
) -> dict[str, Any]:
    """Detect TEXT/MTEXT/ATTRIB whose calibrated bbox crosses the crop boundary.

    Empty/whitespace-only text entities are counted separately in `empty_text_entities`
    instead of inflating `skipped_unsupported_text`.
    """
    if dxf_path is None:
        return {"count": 0, "items": [], "note": "DWG text-clipping pre-check unavailable (DXF conversion failed)"}
    try:
        doc = ezdxf.readfile(str(dxf_path))
        style_map = build_style_font_map(doc)
        layout = doc.layouts.get(layout_name) if layout_name else doc.modelspace()
        cx0, cy0, cx1, cy1 = [float(v) for v in crop_box]
        items: list[dict[str, Any]] = []
        skipped_unsupported = 0
        empty_text_entities = 0
        tol = 1e-6
        for ent, _src in iter_expanded_entities(layout):
            dt = ent.dxftype()
            if dt not in ("TEXT", "MTEXT", "ATTRIB"):
                continue
            raw_txt = (ent.plain_text() if dt == "MTEXT" else (ent.dxf.text or ""))
            if not raw_txt.strip():
                empty_text_entities += 1
                continue
            tb = approx_text_box_calibrated(ent, style_map)
            if tb is None:
                skipped_unsupported += 1
                continue
            x0, y0, x1, y1 = tb
            if not _box_overlap(tb, (cx0, cy0, cx1, cy1), pad=0.0):
                continue
            edges: list[str] = []
            if x0 < cx0 - tol:
                edges.append("left")
            if x1 > cx1 + tol:
                edges.append("right")
            if y0 < cy0 - tol:
                edges.append("bottom")
            if y1 > cy1 + tol:
                edges.append("top")
            if not edges:
                continue
            items.append({
                "text": raw_txt,
                "edges": edges,
                "bbox": [round(x0, 3), round(y0, 3), round(x1, 3), round(y1, 3)],
                "handle": str(getattr(ent.dxf, "handle", "")),
                "type": dt,
            })
        out: dict[str, Any] = {"count": len(items), "items": items[:50]}
        if len(items) > 50:
            out["truncated"] = len(items) - 50
        if skipped_unsupported:
            out["skipped_unsupported_text"] = skipped_unsupported
        if empty_text_entities:
            out["empty_text_entities"] = empty_text_entities
        return out
    except Exception as exc:
        return {"count": 0, "items": [], "note": f"text-clipping pre-check failed: {exc}"}


def _compute_dxf_extents(dxf_path: Path, layout_name: str | None = None) -> tuple[float, float, float, float] | None:
    """Compute overall DXF geometry extents (min_x, min_y, max_x, max_y) for raster mapping."""
    doc = ezdxf.readfile(str(dxf_path))
    style_map = build_style_font_map(doc)
    layout = doc.layouts.get(layout_name) if layout_name else doc.modelspace()
    xs: list[float] = []
    ys: list[float] = []

    def _add(x: float, y: float) -> None:
        if math.isfinite(x) and math.isfinite(y):
            xs.append(x)
            ys.append(y)

    for ent, _src in iter_expanded_entities(layout):
        dt = ent.dxftype()
        try:
            if dt == "LINE":
                _add(float(ent.dxf.start.x), float(ent.dxf.start.y))
                _add(float(ent.dxf.end.x), float(ent.dxf.end.y))
            elif dt == "LWPOLYLINE":
                for p in ent.get_points("xy"):
                    _add(float(p[0]), float(p[1]))
            elif dt in ("CIRCLE", "ARC"):
                cx, cy, r = float(ent.dxf.center.x), float(ent.dxf.center.y), float(ent.dxf.radius)
                _add(cx - r, cy - r)
                _add(cx + r, cy + r)
            elif dt in ("TEXT", "MTEXT", "ATTRIB"):
                tb = approx_text_box_calibrated(ent, style_map)
                if tb is not None:
                    _add(tb[0], tb[1])
                    _add(tb[2], tb[3])
        except Exception:
            continue
    if not xs or not ys:
        return None
    x0, x1 = min(xs), max(xs)
    y0, y1 = min(ys), max(ys)
    if x1 <= x0 or y1 <= y0:
        return None
    return (x0, y0, x1, y1)


def _crop_official_raster_by_dxf_box(
    im: Any,
    dxf_extents: tuple[float, float, float, float],
    crop_box: tuple[float, float, float, float],
    out_png: Path,
) -> tuple[bool, list[int]]:
    """Map DXF model box onto an official AutoCAD PNG/PDF raster image and save crop."""
    W, H = im.size
    fx0, fy0, fx1, fy1 = dxf_extents
    dxf_w, dxf_h = fx1 - fx0, fy1 - fy0
    ink_x0, ink_y0, ink_x1, ink_y1 = 0, 0, W, H

    try:
        rgb = im.convert("RGB")
        # Detect non-white drawing ink frame when AutoCAD -PLOT adds light page margins.
        gray = rgb.convert("L")
        mask = gray.point(lambda p: 255 if p < 248 else 0)
        ink_bb = mask.getbbox()
        if ink_bb is not None:
            ix0, iy0, ix1, iy1 = ink_bb
            iw, ih = ix1 - ix0, iy1 - iy0
            if iw > 0 and ih > 0 and (iw / W) >= 0.65 and (ih / H) >= 0.65:
                dxf_ar = dxf_w / max(dxf_h, 1e-6)
                ink_ar = iw / max(ih, 1e-6)
                if abs(ink_ar / dxf_ar - 1.0) <= 0.15:
                    ink_x0, ink_y0, ink_x1, ink_y1 = ix0, iy0, ix1, iy1
    except Exception:
        pass

    bx0, by0, bx1, by1 = [float(v) for v in crop_box]
    u0 = (bx0 - fx0) / dxf_w
    u1 = (bx1 - fx0) / dxf_w
    v0 = 1.0 - (by1 - fy0) / dxf_h
    v1 = 1.0 - (by0 - fy0) / dxf_h

    px0 = int(round(ink_x0 + u0 * (ink_x1 - ink_x0)))
    px1 = int(round(ink_x0 + u1 * (ink_x1 - ink_x0)))
    py0 = int(round(ink_y0 + v0 * (ink_y1 - ink_y0)))
    py1 = int(round(ink_y0 + v1 * (ink_y1 - ink_y0)))

    px0 = max(0, min(W - 1, px0))
    py0 = max(0, min(H - 1, py0))
    px1 = max(px0 + 1, min(W, px1))
    py1 = max(py0 + 1, min(H, py1))
    cropped = im.crop((px0, py0, px1, py1))
    cropped.save(str(out_png))
    return out_png.is_file(), [px0, py0, px1, py1]


def crop_drawing(
    in_path: Path,
    out_dir: Path,
    boxes: list[dict[str, Any]],
    *,
    dpi: int = 260,
    bg: str = "#FFFFFF",
    layout_name: str | None = None,
    coord_mode: str = "auto",
    manifest_path: Path | None = None,
    accore: Path | None = None,
    source_image: Path | None = None,
    source_pdf: Path | None = None,
    auto_expand: bool = False,
    source_script: Path | None = None,
) -> dict[str, Any]:
    """Export high-resolution crops from DXF/DWG (vector or mapped official PNG/PDF) or PNG/JPG and update manifest."""
    in_path = in_path.resolve()
    out_dir = out_dir.resolve()
    if not in_path.is_file():
        raise FileNotFoundError(f"Input file not found: {in_path}")
    out_dir.mkdir(parents=True, exist_ok=True)
    if not boxes:
        raise ValueError("At least one crop box is required.")

    ext = in_path.suffix.lower()
    is_vector = ext in (".dxf", ".dwg")
    outputs: list[dict[str, Any]] = []
    manifest_entries: list[dict[str, Any]] = []
    cropped_text_warning_count = 0
    src_script_str = str(source_script.resolve()) if source_script else ""

    if is_vector:
        warn_dxf: Path | None = in_path if ext == ".dxf" else None
        tmp_warn_dxf: Path | None = None
        if ext == ".dwg":
            tmp_warn_dxf = _get_temp_root() / f"crop_textcheck_{in_path.stem}.dxf"
            try:
                conv_warn = _convert_file(in_path, tmp_warn_dxf, version="2018", accore=accore)
                warn_dxf = tmp_warn_dxf if conv_warn.get("ok") else None
            except Exception:
                warn_dxf = None

        official_im: Any = None
        dxf_extents: tuple[float, float, float, float] | None = None
        if source_image is not None or source_pdf is not None:
            from PIL import Image
            if warn_dxf is None:
                raise ValueError("--source-image/--source-pdf mapping requires readable DXF geometry")
            dxf_extents = _compute_dxf_extents(warn_dxf, layout_name)
            if dxf_extents is None:
                raise ValueError(f"Could not compute DXF extents for raster mapping: {warn_dxf}")
            if source_image is not None:
                sp = source_image.resolve()
                if not sp.is_file():
                    raise FileNotFoundError(f"source_image not found: {sp}")
                official_im = Image.open(str(sp))
                official_im.load()
            elif source_pdf is not None:
                spdf = source_pdf.resolve()
                if not spdf.is_file():
                    raise FileNotFoundError(f"source_pdf not found: {spdf}")
                import pymupdf
                with pymupdf.open(str(spdf)) as pdf_doc:
                    page = pdf_doc[0]
                    pix = page.get_pixmap(matrix=pymupdf.Matrix(dpi / 72.0, dpi / 72.0), alpha=False)
                    official_im = Image.frombytes("RGB", [pix.width, pix.height], pix.samples)

        try:
            for idx, spec in enumerate(boxes):
                name = str(spec.get("name") or f"crop_{idx + 1}")
                safe_name = re.sub(r"[^\w\-.]+", "_", name).strip("_") or f"crop_{idx + 1}"
                bx = tuple(float(v) for v in spec["box"])
                tw = _cropped_text_warning(warn_dxf, (bx[0], bx[1], bx[2], bx[3]), layout_name)
                expanded_from: list[float] | None = None
                if auto_expand and tw.get("count", 0) > 0:
                    nx0, ny0, nx1, ny1 = bx
                    for item in tw.get("items", []):
                        tb = item.get("bbox")
                        if tb and len(tb) == 4:
                            th = max(float(tb[3]) - float(tb[1]), 2.0)
                            pad = max(5.0, 0.5 * th)
                            nx0 = min(nx0, float(tb[0]) - pad)
                            ny0 = min(ny0, float(tb[1]) - pad)
                            nx1 = max(nx1, float(tb[2]) + pad)
                            ny1 = max(ny1, float(tb[3]) + pad)
                    expanded_from = list(bx)
                    bx = (round(nx0, 3), round(ny0, 3), round(nx1, 3), round(ny1, 3))
                    tw = _cropped_text_warning(warn_dxf, bx, layout_name)

                out_png = out_dir / f"crop_{in_path.stem}_{safe_name}.png"
                if official_im is not None and dxf_extents is not None:
                    png_ok, px_box = _crop_official_raster_by_dxf_box(official_im, dxf_extents, bx, out_png)
                    rec_out: dict[str, Any] = {
                        "name": name,
                        "output": str(out_png),
                        "ok": png_ok,
                        "crop_box": list(bx),
                        "px_box": px_box,
                        "mapped_from": str((source_image or source_pdf).resolve()),
                    }
                    kind_tag = "official_raster_mapped_crop"
                else:
                    r = render_drawing(
                        in_path,
                        out_png,
                        dpi=dpi,
                        bg=bg,
                        layout_name=layout_name,
                        accore=accore,
                        crop_box=(bx[0], bx[1], bx[2], bx[3]),
                    )
                    png_ok = bool(r.get("ok", False)) and out_png.is_file()
                    rec_out = {"name": name, "output": str(out_png), "ok": png_ok, "crop_box": list(bx)}
                    kind_tag = "cad_vector_crop"

                if expanded_from is not None:
                    rec_out["auto_expanded_from"] = expanded_from

                if png_ok and out_png.is_file():
                    png_bytes = out_png.read_bytes()
                    sha = hashlib.sha256(png_bytes).hexdigest()
                    gen_at = datetime.now(timezone.utc).isoformat(timespec="seconds")
                    rec_out.update({"image_sha256": sha, "generated_at": gen_at, "cropped_text_warning": tw})
                    cropped_text_warning_count += int(tw.get("count", 0))
                    manifest_entries.append({
                        "image": str(out_png),
                        "name": name,
                        "source": str(in_path),
                        "region": f"dxf_box={list(bx)}",
                        "kind": kind_tag,
                        "image_sha256": sha,
                        "generated_at": gen_at,
                        "crop_box": list(bx),
                        "cropped_text_warning": tw,
                        "source_script": src_script_str,
                    })
                else:
                    rec_out["cropped_text_warning"] = None
                outputs.append(rec_out)
        finally:
            if official_im is not None:
                try:
                    official_im.close()
                except Exception:
                    pass
            if tmp_warn_dxf is not None:
                try:
                    tmp_warn_dxf.unlink(missing_ok=True)
                except OSError:
                    pass
    else:
        from PIL import Image

        with Image.open(str(in_path)) as im:
            W, H = im.size
            for idx, spec in enumerate(boxes):
                name = str(spec.get("name") or f"crop_{idx + 1}")
                safe_name = re.sub(r"[^\w\-.]+", "_", name).strip("_") or f"crop_{idx + 1}"
                x0, y0, x1, y1 = [float(v) for v in spec["box"]]
                mode = coord_mode
                if mode == "auto":
                    mode = "norm" if (0.0 <= x0 <= 1.0 and 0.0 <= y0 <= 1.0 and 0.0 < x1 <= 1.0 and 0.0 < y1 <= 1.0) else "px"
                if mode == "norm":
                    px_box = (int(round(x0 * W)), int(round(y0 * H)), int(round(x1 * W)), int(round(y1 * H)))
                else:
                    px_box = (int(round(x0)), int(round(y0)), int(round(x1)), int(round(y1)))
                px_box = (
                    max(0, min(W - 1, px_box[0])),
                    max(0, min(H - 1, px_box[1])),
                    max(1, min(W, px_box[2])),
                    max(1, min(H, px_box[3])),
                )
                if px_box[2] <= px_box[0] or px_box[3] <= px_box[1]:
                    raise ValueError(f"Empty raster crop box for '{name}': {px_box}")
                cropped = im.crop(px_box)
                out_png = out_dir / f"crop_{in_path.stem}_{safe_name}.png"
                cropped.save(str(out_png))
                png_ok = out_png.is_file()
                sha = hashlib.sha256(out_png.read_bytes()).hexdigest() if png_ok else ""
                gen_at = datetime.now(timezone.utc).isoformat(timespec="seconds")
                outputs.append({
                    "name": name, "output": str(out_png), "ok": png_ok, "px_box": list(px_box),
                    "image_sha256": sha, "generated_at": gen_at, "cropped_text_warning": None,
                })
                manifest_entries.append({
                    "image": str(out_png),
                    "name": name,
                    "source": str(in_path),
                    "region": f"px_box={list(px_box)}",
                    "kind": "raster_crop",
                    "image_sha256": sha,
                    "generated_at": gen_at,
                    "crop_box": list(px_box),
                    "cropped_text_warning": None,
                    "source_script": src_script_str,
                })

    mf_path = manifest_path or (out_dir / "visual_review_manifest.json")
    mf_info = register_visual_review_entries(mf_path, manifest_entries)
    return {
        "ok": all(o["ok"] for o in outputs),
        "input": str(in_path),
        "out_dir": str(out_dir),
        "crops": outputs,
        "cropped_text_warning_count": cropped_text_warning_count,
        **mf_info,
        "reminder": "Review cropped_text_warning before sign-off: 裁切可能截断边缘文字，必要时扩大裁切框或启用 --auto-expand 重出图。Ensure crops cover dense nodes, view titles/axis bubbles, and rightmost table/note borders; inspect one image at a time.",
    }


def verify_review_manifest(
    manifest_path: Path,
    *,
    min_fact_chars: int = 15,
    strict_blind: bool = False,
) -> dict[str, Any]:
    """Validate visual_review_manifest.json delivery gate (delegates to checklist_guard)."""
    return verify_visual_manifest(
        manifest_path,
        min_fact_chars=min_fact_chars,
        strict_blind=strict_blind,
    )


def batch_inspect_drawings(
    inputs: list[str],
    *,
    accore: Path | None = None,
    near_miss_tol: float = 0.5,
    log_dir: Path | None = None,
    scale: float | None = None,
) -> dict[str, Any]:
    """Run compact summary inspection across multiple DXF/DWG paths or globs, optionally dumping full JSON logs."""
    files: list[Path] = []
    for raw in inputs:
        p = Path(raw)
        if p.is_dir():
            files.extend(sorted(p.glob("*.dxf")))
            files.extend(sorted(p.glob("*.dwg")))
        elif any(ch in raw for ch in "*?[]"):
            files.extend(sorted(Path(m) for m in glob.glob(raw)))
        else:
            files.append(p)
    unique_files = list(dict.fromkeys(f.resolve() for f in files))
    if not unique_files:
        return {"ok": False, "error": "No DXF/DWG files matched inputs."}

    if log_dir is not None:
        log_dir = log_dir.resolve()
        log_dir.mkdir(parents=True, exist_ok=True)

    summaries: list[dict[str, Any]] = []
    all_ok = True
    all_clean = True
    for fp in unique_files:
        full_res = inspect_drawing(fp, accore=accore, near_miss_tol=near_miss_tol, summary_only=False, scale=scale)
        if log_dir is not None:
            (log_dir / f"{fp.stem}_inspect.json").write_text(
                json.dumps(full_res, ensure_ascii=False, indent=2), encoding="utf-8"
            )
        if not full_res.get("ok"):
            all_ok = False
            all_clean = False
            summaries.append({"file": str(fp), "ok": False, "error": full_res.get("error", "inspect failed")})
            continue
        qg = full_res["quality_gates"]
        if not qg.get("all_clean", False):
            all_clean = False
        summaries.append({
            "file": str(fp),
            "ok": True,
            "all_clean": qg["all_clean"],
            "drawing_clean": qg.get("drawing_clean"),
            "structure_clean": qg.get("structure_clean"),
            "audit_grade": qg.get("audit_grade"),
            "verified_complete": qg.get("verified_complete"),
            "warnings_count": qg["warnings_count"],
            "check_stats": full_res["check_stats"],
            "skipped_checks": full_res["skipped_checks"],
            "blind_spot_notices": full_res["blind_spot_notices"],
            "recommended_helpers": full_res.get("recommended_helpers", []),
            "quality_gates": qg,
            "non_empty_issues": {k: v[:5] for k, v in full_res["issues"].items() if v},
        })

    return {
        "ok": all_ok,
        "all_clean": all_clean,
        "file_count": len(unique_files),
        "log_dir": str(log_dir) if log_dir else None,
        "files": summaries,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="AutoCAD 2018+ & ezdxf deterministic CAD bridge")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_new = sub.add_parser("new-gb")
    p_new.add_argument("--sheet", default="A4L", choices=list(SHEETS.keys()))
    p_new.add_argument("--std", default="mech", choices=["mech", "struct"])
    p_new.add_argument("--scale", type=float, default=1.0)
    p_new.add_argument("--title", default="未命名工程图")
    p_new.add_argument("--dwg-no", default="GB-001")
    p_new.add_argument("--material", default="-")
    p_new.add_argument("--designer", default="Engineer")
    p_new.add_argument("--date", default="2026-01-01")
    p_new.add_argument("--out", required=True)

    p_ins = sub.add_parser("inspect")
    p_ins.add_argument("file")
    p_ins.add_argument("--accore", default=None)
    p_ins.add_argument("--near-miss-tol", type=float, default=0.5)
    p_ins.add_argument("--scale", type=float, default=None, help="Optional drawing scale denominator (e.g. 10 for 1:10) to scale member clearance threshold 15/scale")
    p_ins.add_argument("--skip-text-overlap", action="store_true")
    p_ins.add_argument("--ascii-map", action="store_true", help="Include 60x20 ASCII layout helper map (never replaces vision)")
    p_ins.add_argument("--summary", action="store_true", help="Compact summary output with quality_gates and non-empty issues only")

    p_bins = sub.add_parser("batch-inspect")
    p_bins.add_argument("files", nargs="+", help="DXF/DWG paths, directories, or globs")
    p_bins.add_argument("--accore", default=None)
    p_bins.add_argument("--near-miss-tol", type=float, default=0.5)
    p_bins.add_argument("--scale", type=float, default=None, help="Optional drawing scale denominator for member clearance threshold 15/scale")
    p_bins.add_argument("--log-dir", default=None, help="Optional directory to dump full per-file JSON reports")

    p_crop = sub.add_parser("crop")
    p_crop.add_argument("--in", dest="inp", required=True, help="Input .dxf, .dwg, .png, or .jpg")
    p_crop.add_argument("--out-dir", required=True, help="Output directory for crop PNGs")
    p_crop.add_argument("--box", action="append", default=[], help="Crop spec 'name:x0,y0,x1,y1' (repeatable)")
    p_crop.add_argument("--boxes-json", default=None, help="Optional JSON file listing [{name, box:[x0,y0,x1,y1]}]")
    p_crop.add_argument("--coord-mode", default="auto", choices=["auto", "norm", "px"], help="Raster box coordinate mode")
    p_crop.add_argument("--dpi", type=int, default=260)
    p_crop.add_argument("--bg", default="#FFFFFF")
    p_crop.add_argument("--layout", default=None)
    p_crop.add_argument("--manifest", default=None, help="Path to visual_review_manifest.json")
    p_crop.add_argument("--source-image", default=None, help="Optional official AutoCAD PNG to crop via DXF extent coordinate mapping")
    p_crop.add_argument("--source-pdf", default=None, help="Optional official AutoCAD PDF to render & crop via DXF extent coordinate mapping")
    p_crop.add_argument("--auto-expand", action="store_true", help="Automatically expand crop box when edge text would be clipped")
    p_crop.add_argument("--source-script", default=None, help="Optional drawing generator script path recorded in manifest for freshness check")
    p_crop.add_argument("--accore", default=None)

    p_vr = sub.add_parser("verify-review")
    p_vr.add_argument("manifest", help="Path to visual_review_manifest.json")
    p_vr.add_argument("--min-fact-chars", type=int, default=15)
    p_vr.add_argument("--checklist", default=None, help="Optional v4.1 delivery checklist JSON; failures block the review")
    p_vr.add_argument("--strict-blind", action="store_true", help="Enforce strict-blind evidence (text_quotes, geometry_facts, anti-batch-stamping)")

    p_vc = sub.add_parser("verify-checklist")
    p_vc.add_argument("checklist", help="Path to v4.1 delivery checklist JSON")

    p_sb = sub.add_parser("sheet-budget")
    p_sb.add_argument("budget_json", nargs="?", default=None,
                      help="Optional sheet_budget.json file ({sheet|sheet_size, views, margins, strict})")
    p_sb.add_argument("--sheet", default=None, help="Standard sheet A4P..A0L or custom WxH in mm (e.g. 500x350)")
    p_sb.add_argument("--view", action="append", default=[],
                      help="View spec 'name,width_mm,height_mm[,scale]' in model units (repeatable); scale like 1:100, 100 or 0.01")
    p_sb.add_argument("--margins", default=None, help="Optional margins 'left,right,top,bottom' in mm")
    p_sb.add_argument("--min-border-margin", type=float, default=None, help="Optional minimum inner border margin in mm (<4.0 warns BORDER_TOO_TIGHT)")
    p_sb.add_argument("--view-gap", type=float, default=0.0, help="Optional minimum gap between adjacent views in drawn mm during 2D packing")
    p_sb.add_argument("--strict", action="store_true", default=False, help="Exit 1 when strict_ok is false (overflow, unpackable 2D, or over-dense layout)")

    p_conv = sub.add_parser("convert")
    p_conv.add_argument("--in", dest="inp", required=True)
    p_conv.add_argument("--out", required=True)
    p_conv.add_argument("--version", default="2018")
    p_conv.add_argument("--accore", default=None)

    p_plot = sub.add_parser("plot-pdf")
    p_plot.add_argument("--in", dest="inp", required=True)
    p_plot.add_argument("--out", required=True)
    p_plot.add_argument("--sheet", default="A3L", choices=list(PDF_PAPER_NAMES.keys()))
    p_plot.add_argument("--layout", default="Model")
    p_plot.add_argument("--ctb", default="monochrome.ctb")
    p_plot.add_argument("--scale", default="F")
    p_plot.add_argument("--png-out", default=None)
    p_plot.add_argument("--dpi", type=int, default=220)
    p_plot.add_argument("--accore", default=None)

    p_scr = sub.add_parser("run-scr")
    p_scr.add_argument("--in", dest="inp", required=True)
    p_scr.add_argument("--scr", required=True)
    p_scr.add_argument("--accore", default=None)

    p_ren = sub.add_parser("render")
    p_ren.add_argument("--in", dest="inp", required=True)
    p_ren.add_argument("--out", required=True)
    p_ren.add_argument("--dpi", type=int, default=220)
    p_ren.add_argument("--bg", default="#FFFFFF")
    p_ren.add_argument("--layout", default=None)
    p_ren.add_argument("--crop", default=None, help="Optional DXF vector crop 'x0,y0,x1,y1'")
    p_ren.add_argument("--accore", default=None)

    args = parser.parse_args()
    try:
        if args.cmd == "new-gb":
            out_p = Path(args.out).resolve()
            out_p.parent.mkdir(parents=True, exist_ok=True)
            doc, meta = create_gb_doc(
                sheet=args.sheet,
                std=args.std,
                scale=args.scale,
                title=args.title,
                dwg_no=args.dwg_no,
                material=args.material,
                designer=args.designer,
                date_str=args.date,
            )
            doc.saveas(str(out_p))
            result = {"ok": True, "output": str(out_p), **meta}
        elif args.cmd == "inspect":
            result = inspect_drawing(
                Path(args.file),
                Path(args.accore) if args.accore else None,
                near_miss_tol=args.near_miss_tol,
                skip_text_overlap=args.skip_text_overlap,
                include_ascii_map=args.ascii_map,
                summary_only=args.summary,
                scale=args.scale,
            )
        elif args.cmd == "batch-inspect":
            result = batch_inspect_drawings(
                args.files,
                accore=Path(args.accore) if args.accore else None,
                near_miss_tol=args.near_miss_tol,
                log_dir=Path(args.log_dir) if args.log_dir else None,
                scale=args.scale,
            )
        elif args.cmd == "crop":
            box_list: list[dict[str, Any]] = []
            if args.boxes_json:
                raw_b = json.loads(Path(args.boxes_json).read_text(encoding="utf-8"))
                if isinstance(raw_b, dict) and "boxes" in raw_b:
                    raw_b = raw_b["boxes"]
                box_list.extend(raw_b)
            for bspec in args.box:
                box_list.append(_parse_box_spec(bspec))
            result = crop_drawing(
                Path(args.inp),
                Path(args.out_dir),
                box_list,
                dpi=args.dpi,
                bg=args.bg,
                layout_name=args.layout,
                coord_mode=args.coord_mode,
                manifest_path=Path(args.manifest) if args.manifest else None,
                accore=Path(args.accore) if args.accore else None,
                source_image=Path(args.source_image) if args.source_image else None,
                source_pdf=Path(args.source_pdf) if args.source_pdf else None,
                auto_expand=args.auto_expand,
                source_script=Path(args.source_script) if args.source_script else None,
            )
        elif args.cmd == "verify-review":
            result = verify_review_manifest(
                Path(args.manifest),
                min_fact_chars=args.min_fact_chars,
                strict_blind=args.strict_blind,
            )
            if args.checklist:
                guard = check_checklist(Path(args.checklist))
                result["checklist_guard"] = guard
                result["ok"] = bool(result.get("ok", False)) and bool(guard["ok"])
        elif args.cmd == "verify-checklist":
            result = check_checklist(Path(args.checklist))
        elif args.cmd == "sheet-budget":
            from cad_layout_helper import check_sheet_capacity
            sb_data: dict[str, Any] = {}
            if args.budget_json:
                raw_cfg = json.loads(Path(args.budget_json).read_text(encoding="utf-8"))
                if isinstance(raw_cfg, list):
                    sb_data = {"views": raw_cfg}
                elif isinstance(raw_cfg, dict):
                    sb_data = raw_cfg
                else:
                    raise ValueError("sheet-budget JSON must be an object or a views array")
            sheet_from_json = sb_data.get("sheet", sb_data.get("sheet_size", sb_data.get("paper")))
            if args.sheet is not None:
                sheet_raw: Any = args.sheet
            elif sheet_from_json is not None:
                sheet_raw = sheet_from_json
            else:
                raise ValueError("sheet-budget requires --sheet or a 'sheet'/'sheet_size' key in the JSON file")
            if isinstance(sheet_raw, str) and "x" not in sheet_raw.lower() and "×" not in sheet_raw:
                sheet_arg: Any = sheet_raw
            elif isinstance(sheet_raw, str):
                m_custom = re.fullmatch(r"\s*(\d+(?:\.\d+)?)\s*[xX×]\s*(\d+(?:\.\d+)?)\s*", sheet_raw)
                if not m_custom:
                    raise ValueError(f"Invalid sheet specification: {sheet_raw!r}")
                sheet_arg = (float(m_custom.group(1)), float(m_custom.group(2)))
            else:
                sheet_arg = sheet_raw
            json_views = sb_data.get("views", [])
            if not isinstance(json_views, list):
                raise ValueError("sheet-budget JSON 'views' must be a list")
            sb_views: list[dict[str, Any]] = []
            for item in json_views:
                if not isinstance(item, dict):
                    raise ValueError("sheet-budget JSON view entries must be objects")
                vj: dict[str, Any] = {
                    "name": item.get("name", ""),
                    "width": item.get("width", item.get("w")),
                    "height": item.get("height", item.get("h")),
                }
                for opt_k in ("scale", "scale_x", "scale_y", "pad_w", "pad_h"):
                    if item.get(opt_k) is not None:
                        vj[opt_k] = item.get(opt_k)
                sb_views.append(vj)
            for spec in args.view:
                parts = [p.strip() for p in spec.split(",")]
                if len(parts) not in (3, 4):
                    raise ValueError(f"Invalid --view '{spec}', expected 'name,width,height,scale'")
                v: dict[str, Any] = {"name": parts[0], "width": float(parts[1]), "height": float(parts[2])}
                if len(parts) == 4 and parts[3]:
                    v["scale"] = parts[3]
                sb_views.append(v)
            if not sb_views:
                raise ValueError("sheet-budget requires at least one view (--view or JSON 'views')")
            sb_margins: dict[str, float] | None = None
            json_margins = sb_data.get("margins")
            if json_margins is not None:
                if isinstance(json_margins, dict):
                    sb_margins = {k: float(v) for k, v in json_margins.items() if k in ("left", "right", "top", "bottom")}
                elif isinstance(json_margins, (list, tuple)) and len(json_margins) == 4:
                    sb_margins = {"left": float(json_margins[0]), "right": float(json_margins[1]),
                                  "top": float(json_margins[2]), "bottom": float(json_margins[3])}
                else:
                    raise ValueError("sheet-budget JSON 'margins' must be an object or [left,right,top,bottom]")
            if args.margins:
                mp = [float(x.strip()) for x in args.margins.split(",")]
                if len(mp) != 4:
                    raise ValueError(f"Invalid --margins '{args.margins}', expected 'left,right,top,bottom'")
                sb_margins = {"left": mp[0], "right": mp[1], "top": mp[2], "bottom": mp[3]}
            if args.budget_json and not args.strict and "strict" in sb_data:
                args.strict = bool(sb_data.get("strict"))
            min_bm = args.min_border_margin if args.min_border_margin is not None else sb_data.get("min_border_margin_mm")
            vgap = args.view_gap if args.view_gap else float(sb_data.get("view_gap_mm", 0.0) or 0.0)
            result = check_sheet_capacity(
                sheet_arg,
                sb_views,
                sb_margins,
                min_border_margin_mm=min_bm,
                view_gap_mm=vgap,
            )
        elif args.cmd == "convert":
            result = _convert_file(
                Path(args.inp),
                Path(args.out),
                version=args.version,
                accore=Path(args.accore) if args.accore else None,
            )
        elif args.cmd == "plot-pdf":
            result = plot_pdf_native(
                Path(args.inp),
                Path(args.out),
                sheet=args.sheet,
                layout=args.layout,
                ctb=args.ctb,
                scale=args.scale,
                png_out=Path(args.png_out) if args.png_out else None,
                dpi=args.dpi,
                accore=Path(args.accore) if args.accore else None,
            )
        elif args.cmd == "run-scr":
            scr_text = Path(args.scr).read_text(encoding="utf-8")
            result = _run_accore_script(Path(args.inp).resolve(), scr_text, accore=_find_accore(args.accore))
            result["ok"] = result["returncode"] == 0
        elif args.cmd == "render":
            cb = None
            if args.crop:
                vals = [float(v.strip()) for v in args.crop.split(",")]
                if len(vals) != 4:
                    raise ValueError(f"Expected 4 floats for --crop: {args.crop}")
                cb = (vals[0], vals[1], vals[2], vals[3])
            result = render_drawing(
                Path(args.inp),
                Path(args.out),
                dpi=args.dpi,
                bg=args.bg,
                layout_name=args.layout,
                accore=Path(args.accore) if args.accore else None,
                crop_box=cb,
            )
        else:
            raise ValueError(f"Unknown command: {args.cmd}")
    except Exception as exc:
        print(json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False, indent=2))
        return 1

    print(json.dumps(result, ensure_ascii=False, indent=2))
    if args.cmd == "sheet-budget" and args.strict and not result.get("strict_ok", False):
        return 1
    return 0 if result.get("ok", False) else 1


if __name__ == "__main__":
    raise SystemExit(main())
