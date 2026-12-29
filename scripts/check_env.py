#!/usr/bin/env python3
"""check_env.py — Auto-detect Python libraries, AutoCAD (2018~2026), Revit (2016~2025), and Office XSL.

Run this script first in any new machine/session so an AI assistant knows exact local tool paths
and available capabilities without guessing.
"""

from __future__ import annotations

import argparse
import importlib
import json
import os
import platform
import shutil
import sys
from pathlib import Path
from typing import Any

try:
    import winreg
except ImportError:
    winreg = None  # type: ignore

KIT_ROOT = Path(__file__).resolve().parent.parent
CONFIG_PATH = KIT_ROOT / "env_config.json"

CORE_PACKAGES = [
    ("ezdxf", "ezdxf"),
    ("shapely", "shapely"),
    ("matplotlib", "matplotlib"),
    ("PIL", "pillow"),
    ("fontTools", "fonttools"),
    ("numpy", "numpy"),
    ("scipy", "scipy"),
    ("anastruct", "anastruct"),
    ("pymupdf", "pymupdf"),
    ("docx", "python-docx"),
    ("lxml", "lxml"),
    ("latex2mathml", "latex2mathml"),
    ("mathml2omml", "mathml2omml"),
]

OPTIONAL_PACKAGES = [
    ("sectionproperties", "sectionproperties"),
    ("concreteproperties", "concreteproperties"),
]


def _scan_registry_autodesk(product_subkey: str, exe_name: str) -> list[Path]:
    found: list[Path] = []
    if winreg is None:
        return found
    roots = [
        (winreg.HKEY_LOCAL_MACHINE, rf"SOFTWARE\Autodesk\{product_subkey}"),
        (winreg.HKEY_CURRENT_USER, rf"SOFTWARE\Autodesk\{product_subkey}"),
    ]
    for hkey, sub in roots:
        try:
            with winreg.OpenKey(hkey, sub) as k:
                i = 0
                while True:
                    try:
                        ver_name = winreg.EnumKey(k, i)
                        i += 1
                    except OSError:
                        break
                    try:
                        with winreg.OpenKey(k, ver_name) as vk:
                            # Direct AcadLocation / InstallLocation
                            for val_name in ("AcadLocation", "InstallLocation", "Location"):
                                try:
                                    loc, _ = winreg.QueryValueEx(vk, val_name)
                                    cand = Path(str(loc)) / exe_name
                                    if cand.is_file():
                                        found.append(cand)
                                except OSError:
                                    pass
                            # Nested locale keys (e.g. ACAD-1001:804 for AutoCAD 2018 zh-CN)
                            j = 0
                            while True:
                                try:
                                    loc_key = winreg.EnumKey(vk, j)
                                    j += 1
                                except OSError:
                                    break
                                try:
                                    with winreg.OpenKey(vk, loc_key) as lk:
                                        for val_name in ("AcadLocation", "InstallLocation", "Location"):
                                            try:
                                                loc, _ = winreg.QueryValueEx(lk, val_name)
                                                cand = Path(str(loc)) / exe_name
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


def find_all_autocad() -> list[dict[str, str]]:
    candidates: list[Path] = []
    for var in ("AUTOCAD_CORE_CONSOLE", "ACCORE_PATH"):
        env_p = os.environ.get(var)
        if env_p and Path(env_p).is_file():
            candidates.append(Path(env_p))

    which_p = shutil.which("accoreconsole.exe")
    if which_p:
        candidates.append(Path(which_p))

    candidates.extend(_scan_registry_autodesk("AutoCAD", "accoreconsole.exe"))

    years = ["2018", "2019", "2020", "2021", "2022", "2023", "2024", "2025", "2026", "2017", "2016"]
    drives = ["C:", "D:", "E:", "F:"]
    patterns = [
        "{d}\\Program Files\\Autodesk\\AutoCAD {y}\\accoreconsole.exe",
        "{d}\\Autodesk\\AutoCAD {y}\\accoreconsole.exe",
        "{d}\\CAD{y}\\AutoCAD {y}\\accoreconsole.exe",
        "{d}\\AutoCAD {y}\\accoreconsole.exe",
    ]
    for d in drives:
        if not Path(d + "\\").exists():
            continue
        for y in years:
            for pat in patterns:
                p = Path(pat.format(d=d, y=y))
                if p.is_file():
                    candidates.append(p)

    seen: set[str] = set()
    results: list[dict[str, str]] = []
    for p in candidates:
        rp = str(p.resolve())
        key = rp.lower()
        if key in seen:
            continue
        seen.add(key)
        acad_exe = p.parent / "acad.exe"
        results.append({
            "accoreconsole": rp,
            "acad_exe": str(acad_exe.resolve()) if acad_exe.is_file() else "",
            "folder": str(p.parent.resolve()),
        })
    return results


def find_all_revit() -> list[dict[str, str]]:
    candidates: list[Path] = []
    env_p = os.environ.get("REVIT_PATH")
    if env_p and Path(env_p).is_file():
        candidates.append(Path(env_p))

    candidates.extend(_scan_registry_autodesk("Revit", "Revit.exe"))

    years = ["2016", "2017", "2018", "2019", "2020", "2021", "2022", "2023", "2024", "2025"]
    drives = ["C:", "D:", "E:", "F:"]
    patterns = [
        "{d}\\Program Files\\Autodesk\\Revit {y}\\Revit.exe",
        "{d}\\Autodesk\\Revit {y}\\Revit.exe",
        "{d}\\revit\\Revit {y}\\Revit.exe",
        "{d}\\Revit {y}\\Revit.exe",
    ]
    for d in drives:
        if not Path(d + "\\").exists():
            continue
        for y in years:
            for pat in patterns:
                p = Path(pat.format(d=d, y=y))
                if p.is_file():
                    candidates.append(p)

    seen: set[str] = set()
    results: list[dict[str, str]] = []
    for p in candidates:
        rp = str(p.resolve())
        key = rp.lower()
        if key in seen:
            continue
        seen.add(key)
        api_dll = p.parent / "RevitAPI.dll"
        results.append({
            "revit_exe": rp,
            "revit_api_dll": str(api_dll.resolve()) if api_dll.is_file() else "",
            "folder": str(p.parent.resolve()),
        })
    return results


def find_mml2omml_xsl() -> str:
    env_p = os.environ.get("MML2OMML_XSL")
    if env_p and Path(env_p).is_file():
        return str(Path(env_p).resolve())
    candidates = [
        Path(r"C:\Program Files\Microsoft Office\root\Office16\MML2OMML.XSL"),
        Path(r"C:\Program Files (x86)\Microsoft Office\root\Office16\MML2OMML.XSL"),
        Path(r"C:\Program Files\Microsoft Office\Office16\MML2OMML.XSL"),
        Path(r"C:\Program Files (x86)\Microsoft Office\Office16\MML2OMML.XSL"),
        Path(r"C:\Program Files\Microsoft Office\Office15\MML2OMML.XSL"),
        Path(r"C:\Program Files (x86)\Microsoft Office\Office15\MML2OMML.XSL"),
    ]
    for p in candidates:
        if p.is_file():
            return str(p.resolve())
    return ""


def check_packages(pkg_list: list[tuple[str, str]]) -> dict[str, Any]:
    installed: dict[str, str] = {}
    missing: list[str] = []
    for mod_name, pip_name in pkg_list:
        try:
            mod = importlib.import_module(mod_name)
            ver = getattr(mod, "__version__", "installed")
            installed[pip_name] = str(ver)
        except Exception:
            missing.append(pip_name)
    return {"installed": installed, "missing": missing}


def main() -> int:
    parser = argparse.ArgumentParser(description="Check local CAD/Revit/Python environment")
    parser.add_argument("--write-config", action="store_true", help="Write detected paths to env_config.json")
    args = parser.parse_args()

    core = check_packages(CORE_PACKAGES)
    opt = check_packages(OPTIONAL_PACKAGES)
    autocads = find_all_autocad()
    revits = find_all_revit()
    xsl = find_mml2omml_xsl()

    preferred_accore = autocads[0]["accoreconsole"] if autocads else ""
    preferred_revit = revits[0]["revit_exe"] if revits else ""

    report: dict[str, Any] = {
        "os": platform.platform(),
        "python": {
            "executable": sys.executable,
            "version": platform.python_version(),
            "arch": platform.architecture()[0],
        },
        "core_packages": core,
        "optional_packages": opt,
        "autocad_installations": autocads,
        "preferred_accoreconsole": preferred_accore,
        "revit_installations": revits,
        "preferred_revit": preferred_revit,
        "word_omml_backend": {
            "office_mml2omml_xsl": xsl,
            "pure_python_mathml2omml": "mathml2omml" in core["installed"],
            "ready": bool(xsl) or ("mathml2omml" in core["installed"]),
        },
        "kit_root": str(KIT_ROOT),
        "all_core_ready": len(core["missing"]) == 0,
    }

    if args.write_config:
        cfg = {
            "python_executable": sys.executable,
            "accoreconsole_path": preferred_accore,
            "revit_path": preferred_revit,
            "mml2omml_xsl_path": xsl,
        }
        CONFIG_PATH.write_text(json.dumps(cfg, ensure_ascii=False, indent=2), encoding="utf-8")
        report["config_written"] = str(CONFIG_PATH)

    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
