#!/usr/bin/env python3
"""cad_bridge.py — High-precision deterministic CAD bridge for AutoCAD 2018+ & ezdxf.

Subcommands:
  new-gb        Create a GB/T standard DXF template (mech or arch/structural layers, CJK typeface metadata, border, title block)
  inspect       Audit DXF or DWG geometry, DXF integrity, CJK style mapping, fake dimension overrides, near-miss gaps,
                self-intersections, text/line/circle collisions, engineering lint, skipped-check disclosure, Paper Space
                viewport scales, and optional ASCII layout helper map
  batch-inspect Run compact summary inspection across multiple DXF/DWG files with optional full-log dump
  crop          Export high-DPI vector (DXF/DWG) or raster (PNG/JPG) local detail crops and register visual_review_manifest.json
  verify-review Validate visual_review_manifest.json delivery gate (blocks unverified or empty-fact sign-offs)
  convert       Convert DXF <-> DWG using native AutoCAD accoreconsole.exe (2018~2026 auto-detected)
  plot-pdf      Plot DXF/DWG to true vector PDF via native AutoCAD -PLOT (and optional PNG via pymupdf)
  run-scr       Execute a .scr (or AutoLISP-calling) script on a DWG/DXF inside accoreconsole.exe
  render        Render Model or Paper Space layout of DXF/DWG to crisp PNG preview (CleanCJKBackend, optional crop_box)
"""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
import glob
import json
import math
import os
import re
import shutil
import subprocess
import tempfile
from collections import Counter
from pathlib import Path
from typing import Any

import ezdxf
from ezdxf import units
from ezdxf.addons.drawing import Frontend, RenderContext
from ezdxf.addons.drawing.matplotlib import MatplotlibBackend, to_matplotlib_path
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib import font_manager
from matplotlib.patches import PathPatch
from shapely.geometry import LineString, Point, box as shapely_box
from shapely.strtree import STRtree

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


def _convert_file(in_path: Path, out_path: Path, *, version: str = "2018", accore: Path | None = None) -> dict[str, Any]:
    in_path = in_path.resolve()
    out_path = out_path.resolve()
    if not in_path.is_file():
        raise FileNotFoundError(f"Input file not found: {in_path}")
    out_path.parent.mkdir(parents=True, exist_ok=True)
    if out_path.exists():
        out_path.unlink()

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


def _approx_text_box(entity: Any) -> tuple[float, float, float, float] | None:
    """Lightweight axis-aligned bounding box estimator for TEXT/MTEXT collision screening."""
    try:
        dt = entity.dxftype()
        if dt == "TEXT":
            txt = entity.dxf.text or ""
            h = float(entity.dxf.height)
            ins = entity.dxf.get("align_point", entity.dxf.insert) if entity.dxf.halign or entity.dxf.valign else entity.dxf.insert
            x, y = float(ins.x), float(ins.y)
            rot = float(entity.dxf.get("rotation", 0.0))
            if abs(rot % 180.0) > 5.0:
                return None
            # Estimate rendered width: CJK char ≈ 1.0*h, ASCII ≈ 0.58*h
            w = sum(1.0 if ord(ch) > 127 else 0.58 for ch in txt) * h * float(entity.dxf.get("width", 1.0))
            if w <= 0 or h <= 0:
                return None
            ha = int(entity.dxf.get("halign", 0))
            va = int(entity.dxf.get("valign", 0))
            x0 = x - w / 2 if ha in (1, 4) else (x - w if ha == 2 else x)
            y0 = y - h / 2 if va == 2 or ha == 4 else (y - h if va == 3 else y)
            return (x0, y0, x0 + w, y0 + h)
        elif dt == "MTEXT":
            txt = entity.plain_text() or ""
            if not txt.strip():
                return None
            lines = txt.splitlines()
            h = float(entity.dxf.char_height)
            max_line_w = max(sum(1.0 if ord(ch) > 127 else 0.58 for ch in ln) for ln in lines) * h
            total_h = max(h, len(lines) * h * 1.45)
            ins = entity.dxf.insert
            x, y = float(ins.x), float(ins.y)
            ap = int(entity.dxf.get("attachment_point", 1))
            if ap in (1, 4, 7):
                x0 = x
            elif ap in (2, 5, 8):
                x0 = x - max_line_w / 2
            else:
                x0 = x - max_line_w
            if ap in (1, 2, 3):
                y0 = y - total_h
            elif ap in (4, 5, 6):
                y0 = y - total_h / 2
            else:
                y0 = y
            return (x0, y0, x0 + max_line_w, y0 + total_h)
    except Exception:
        return None
    return None


def _box_overlap(a: tuple[float, float, float, float], b: tuple[float, float, float, float], pad: float = 0.0) -> bool:
    return (a[0] + pad < b[2] - pad) and (a[2] - pad > b[0] + pad) and (a[1] + pad < b[3] - pad) and (a[3] - pad > b[1] + pad)


MAX_ENDPOINTS = 6000
MAX_TEXT_BOXES = 3000
MAX_COLLISION_LINES = 20000
MAX_COLLISION_CIRCLES = 5000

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


def inspect_drawing(
    in_path: Path,
    accore: Path | None = None,
    *,
    near_miss_tol: float = 0.5,
    dim_override_tol: float = 0.01,
    skip_text_overlap: bool = False,
    include_ascii_map: bool = False,
    summary_only: bool = False,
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

    auditor = doc.audit()
    msp = doc.modelspace()
    entity_counts: Counter[str] = Counter()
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
    skipped_checks: list[dict[str, Any]] = []
    blind_spot_notices: list[str] = []
    min_x, min_y = math.inf, math.inf
    max_x, max_y = -math.inf, -math.inf

    def expand_pt(x: float, y: float) -> None:
        nonlocal min_x, min_y, max_x, max_y
        if math.isfinite(x) and math.isfinite(y):
            min_x = min(min_x, x)
            min_y = min(min_y, y)
            max_x = max(max_x, x)
            max_y = max(max_y, y)

    for e in msp:
        dxftype = e.dxftype()
        handle = e.dxf.handle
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
            if layer not in ("图框标题栏", "剖面线", "剖面填充", "视口_不打印"):
                collision_lines.append((handle, layer, LineString([s, t])))

        elif dxftype == "LWPOLYLINE":
            raw_pts = list(e.get_points("xyseb"))
            pts = [(float(p[0]), float(p[1])) for p in raw_pts]
            for px, py in pts:
                expand_pt(px, py)
            if len(pts) >= 3 and not e.closed:
                gap = math.hypot(pts[0][0] - pts[-1][0], pts[0][1] - pts[-1][1])
                if gap <= 0.05:
                    unclosed_near.append({"handle": handle, "layer": layer, "gap_mm": round(gap, 5), "start": list(_round_pt(pts[0]))})
            if len(pts) >= 2 and not any(abs(p[4]) > 1e-9 for p in raw_pts):
                check_pts = pts + ([pts[0]] if e.closed else [])
                # Drop consecutive duplicate vertices before checking simplicity
                cleaned = [check_pts[0]]
                for p in check_pts[1:]:
                    if math.hypot(p[0] - cleaned[-1][0], p[1] - cleaned[-1][1]) > 1e-6:
                        cleaned.append(p)
                if len(cleaned) >= 4:
                    if not LineString(cleaned).is_simple:
                        self_intersections.append({"handle": handle, "layer": layer})
                if len(cleaned) >= 2 and layer not in ("图框标题栏", "剖面线", "剖面填充", "视口_不打印"):
                    collision_lines.append((handle, layer, LineString(cleaned)))

        elif dxftype in ("CIRCLE", "ARC"):
            cx, cy = float(e.dxf.center.x), float(e.dxf.center.y)
            r = float(e.dxf.radius)
            expand_pt(cx - r, cy - r)
            expand_pt(cx + r, cy + r)
            if r > 1e-6 and layer not in ("图框标题栏", "剖面线", "剖面填充", "视口_不打印"):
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

        elif dxftype in ("TEXT", "MTEXT"):
            try:
                ins = e.dxf.insert
                expand_pt(float(ins.x), float(ins.y))
            except Exception:
                pass
            if not skip_text_overlap:
                tb = _approx_text_box(e)
                if tb is not None:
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

    # STRtree text-vs-line collision screening
    text_line_collisions: list[dict[str, Any]] = []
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
        tree = STRtree(line_geoms)
        for h_txt, txt_val, (x0, y0, x1, y1) in text_boxes:
            tb_h = max(y1 - y0, 0.1)
            shrink = tb_h * 0.10
            if (x1 - x0) <= 2 * shrink or (y1 - y0) <= 2 * shrink:
                core = shapely_box(x0, y0, x1, y1)
            else:
                core = shapely_box(x0 + shrink, y0 + shrink, x1 - shrink, y1 - shrink)
            hit_idxs = tree.query(core, predicate="intersects")
            for idx in hit_idxs:
                hl, lyr, ln = collision_lines[int(idx)]
                inter = core.intersection(ln)
                if not inter.is_empty and getattr(inter, "length", 0.0) > tb_h * 0.18:
                    text_line_collisions.append({
                        "text_handle": h_txt,
                        "text": txt_val,
                        "line_handle": hl,
                        "line_layer": lyr,
                        "overlap_len": round(float(inter.length), 2),
                    })
                    if len(text_line_collisions) >= 40:
                        break
            if len(text_line_collisions) >= 40:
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
        circ_disks = [Point(cx, cy).buffer(r, resolution=16) for _, _, cx, cy, r in collision_circles]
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

    engineering_lint = _scan_engineering_lint(doc)

    # Explicit blind-spot disclosure so callers never mistake no-op checks for verified pass
    dim_count = int(entity_counts.get("DIMENSION", 0))
    if dim_count == 0:
        blind_spot_notices.append(
            "Native DIMENSION entity count is 0 (likely self-drawn LINE+TEXT dimensions); "
            "dimension_override_mismatches did not validate displayed dimension values."
        )
    if skipped_checks:
        names = ", ".join(s["check"] for s in skipped_checks)
        blind_spot_notices.append(f"Skipped checks due to limits or flags: {names}.")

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
    all_clean = (
        len(zero_len) == 0
        and len(dup_lines) == 0
        and len(unclosed_near) == 0
        and len(self_intersections) == 0
        and len(dim_override_mismatches) == 0
        and len(auditor.errors) == 0
    )
    warnings_count = (
        len(near_miss_gaps)
        + len(text_overlaps)
        + len(text_line_collisions)
        + len(text_circle_collisions)
        + len(text_issues)
        + len(engineering_lint)
        + len(auditor.fixes)
    )

    check_stats = {
        "text_count": len(text_boxes),
        "line_count": len(collision_lines),
        "circle_count": len(collision_circles),
        "endpoint_count": len(endpoints),
        "dimension_count": dim_count,
    }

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
        "skipped_checks": skipped_checks,
        "blind_spot_notices": blind_spot_notices,
        "text_styles": styles,
        "viewport_scales": viewport_scales,
        "bbox": bbox,
        "quality_gates": {
            "zero_length_lines": len(zero_len),
            "duplicate_lines": len(dup_lines),
            "unclosed_near_polylines": len(unclosed_near),
            "self_intersections": len(self_intersections),
            "dimension_override_mismatches": len(dim_override_mismatches),
            "dxf_audit_errors": len(auditor.errors),
            "dxf_audit_fixes": len(auditor.fixes),
            "near_miss_gaps": len(near_miss_gaps),
            "text_overlaps": len(text_overlaps),
            "text_line_collisions": len(text_line_collisions),
            "text_circle_collisions": len(text_circle_collisions),
            "text_issues": len(text_issues),
            "engineering_lint": len(engineering_lint),
            "skipped_checks": len(skipped_checks),
            "all_clean": all_clean,
            "warnings_count": warnings_count,
        },
        "issues": {
            "zero_length_lines": zero_len[:10],
            "duplicate_lines": dup_lines[:10],
            "unclosed_near_polylines": unclosed_near[:10],
            "self_intersections": self_intersections[:10],
            "dimension_override_mismatches": dim_override_mismatches[:10],
            "formatted_dim_overrides": formatted_dim_overrides[:10],
            "dxf_audit_errors": [str(x) for x in auditor.errors[:10]],
            "dxf_audit_fixes": [str(x) for x in auditor.fixes[:10]],
            "near_miss_gaps": near_miss_gaps[:15],
            "text_overlaps": text_overlaps[:15],
            "text_line_collisions": text_line_collisions[:20],
            "text_circle_collisions": text_circle_collisions[:20],
            "text_issues": text_issues[:15],
            "engineering_lint": engineering_lint[:20],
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
            "skipped_checks": skipped_checks,
            "blind_spot_notices": blind_spot_notices,
            "quality_gates": result_dict["quality_gates"],
            "non_empty_issues": compact_issues,
        }
        return compact

    return result_dict


def _configure_cjk_matplotlib() -> None:
    candidates = ["SimSun", "Microsoft YaHei", "SimHei", "DengXian"]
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
        out_pdf.unlink()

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
) -> dict[str, Any]:
    """Export local high-resolution crops from DXF/DWG (vector) or PNG/JPG (raster) and update manifest."""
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

    if is_vector:
        for idx, spec in enumerate(boxes):
            name = str(spec.get("name") or f"crop_{idx + 1}")
            safe_name = re.sub(r"[^\w\-.]+", "_", name).strip("_") or f"crop_{idx + 1}"
            bx = tuple(float(v) for v in spec["box"])
            out_png = out_dir / f"crop_{in_path.stem}_{safe_name}.png"
            r = render_drawing(
                in_path,
                out_png,
                dpi=dpi,
                bg=bg,
                layout_name=layout_name,
                accore=accore,
                crop_box=(bx[0], bx[1], bx[2], bx[3]),
            )
            outputs.append({"name": name, "output": str(out_png), "ok": r.get("ok", False), "crop_box": list(bx)})
            if r.get("ok", False):
                manifest_entries.append({
                    "image": str(out_png),
                    "name": name,
                    "source": str(in_path),
                    "region": f"dxf_box={list(bx)}",
                    "kind": "cad_vector_crop",
                })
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
                outputs.append({"name": name, "output": str(out_png), "ok": out_png.is_file(), "px_box": list(px_box)})
                manifest_entries.append({
                    "image": str(out_png),
                    "name": name,
                    "source": str(in_path),
                    "region": f"px_box={list(px_box)}",
                    "kind": "raster_crop",
                })

    mf_path = manifest_path or (out_dir / "visual_review_manifest.json")
    mf_info = register_visual_review_entries(mf_path, manifest_entries)
    return {
        "ok": all(o["ok"] for o in outputs),
        "input": str(in_path),
        "out_dir": str(out_dir),
        "crops": outputs,
        **mf_info,
        "reminder": "Ensure crops cover dense nodes, view titles/axis bubbles, and rightmost table/note borders; inspect one image at a time.",
    }


def verify_review_manifest(manifest_path: Path, *, min_fact_chars: int = 15) -> dict[str, Any]:
    """Validate visual_review_manifest.json delivery gate."""
    manifest_path = manifest_path.resolve()
    if not manifest_path.is_file():
        return {"ok": False, "error": f"Manifest file not found: {manifest_path}"}
    data = json.loads(manifest_path.read_text(encoding="utf-8"))
    items = data.get("items", [])
    if not items:
        return {"ok": False, "error": "Manifest contains zero items.", "manifest": str(manifest_path)}

    counts = Counter()
    failures: list[dict[str, Any]] = []
    for idx, it in enumerate(items):
        status = str(it.get("status", "UNVERIFIED")).strip().upper()
        img = str(it.get("image", ""))
        name = str(it.get("name", f"item_{idx}"))
        counts[status] += 1

        if not img or not Path(img).is_file():
            failures.append({"name": name, "reason": "image_missing", "image": img})
            continue

        if status in ("VERIFIED_PASS", "VERIFIED_ISSUES"):
            facts = str(it.get("visible_facts", "")).strip()
            if len(facts) < min_fact_chars or facts.lower() in _GENERIC_FACTS:
                failures.append({
                    "name": name,
                    "status": status,
                    "reason": f"visible_facts too short or generic (need >= {min_fact_chars} chars describing concrete geometry/text)",
                })
        elif status == "UNVERIFIED_NO_VISION":
            err = str(it.get("vision_error", "")).strip()
            if len(err) < 8:
                failures.append({
                    "name": name,
                    "status": status,
                    "reason": "UNVERIFIED_NO_VISION requires verbatim non-empty vision_error (>= 8 chars)",
                })
        else:
            failures.append({
                "name": name,
                "status": status,
                "reason": "Item is UNVERIFIED or has invalid status (must inspect or record genuine vision_error)",
            })

    ok = len(failures) == 0 and counts.get("UNVERIFIED", 0) == 0
    return {
        "ok": ok,
        "manifest": str(manifest_path),
        "total": len(items),
        "status_counts": dict(counts),
        "failures": failures,
    }


def batch_inspect_drawings(
    inputs: list[str],
    *,
    accore: Path | None = None,
    near_miss_tol: float = 0.5,
    log_dir: Path | None = None,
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
        full_res = inspect_drawing(fp, accore=accore, near_miss_tol=near_miss_tol, summary_only=False)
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
            "warnings_count": qg["warnings_count"],
            "check_stats": full_res["check_stats"],
            "skipped_checks": full_res["skipped_checks"],
            "blind_spot_notices": full_res["blind_spot_notices"],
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
    p_ins.add_argument("--skip-text-overlap", action="store_true")
    p_ins.add_argument("--ascii-map", action="store_true", help="Include 60x20 ASCII layout helper map (never replaces vision)")
    p_ins.add_argument("--summary", action="store_true", help="Compact summary output with quality_gates and non-empty issues only")

    p_bins = sub.add_parser("batch-inspect")
    p_bins.add_argument("files", nargs="+", help="DXF/DWG paths, directories, or globs")
    p_bins.add_argument("--accore", default=None)
    p_bins.add_argument("--near-miss-tol", type=float, default=0.5)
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
    p_crop.add_argument("--accore", default=None)

    p_vr = sub.add_parser("verify-review")
    p_vr.add_argument("manifest", help="Path to visual_review_manifest.json")
    p_vr.add_argument("--min-fact-chars", type=int, default=15)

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
            )
        elif args.cmd == "batch-inspect":
            result = batch_inspect_drawings(
                args.files,
                accore=Path(args.accore) if args.accore else None,
                near_miss_tol=args.near_miss_tol,
                log_dir=Path(args.log_dir) if args.log_dir else None,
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
            )
        elif args.cmd == "verify-review":
            result = verify_review_manifest(Path(args.manifest), min_fact_chars=args.min_fact_chars)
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
    return 0 if result.get("ok", False) else 1


if __name__ == "__main__":
    raise SystemExit(main())
