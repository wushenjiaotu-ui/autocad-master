#!/usr/bin/env python3
"""revit2016_bridge.py — Zero-VS offline C# compiler verifier & one-click .addin deployer for Revit 2016.

Uses Windows' built-in .NET Framework 4.x C# 5 compiler (csc.exe) linked directly against the local
Revit 2016 `RevitAPI.dll` and `RevitAPIUI.dll`.

Subcommands:
  check           Detect csc.exe, Revit 2016 install dir, RevitAPI.dll, RevitAPIUI.dll, and Addins\2016 dir
  compile-verify  Compile a C# (.cs) file against real Revit 2016 DLLs to guarantee 0 syntax/API errors
  install-addin   Compile a C# IExternalCommand to .dll and register a .addin under Revit 2016 Addins
  uninstall-addin Remove the CourseDesignAI .addin manifest and clean up unlocked DLLs
  smoke-test      Run compile-verify on examples/revit2016_smoke_cmd.cs against local Revit 2016 DLLs
"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import tempfile
import time
import uuid
from xml.sax.saxutils import escape as xml_escape
from pathlib import Path
from typing import Any

try:
    import winreg
except ImportError:
    winreg = None  # type: ignore

KIT_ROOT = Path(__file__).resolve().parent.parent
CONFIG_PATH = KIT_ROOT / "env_config.json"

CSC_CANDIDATES = [
    Path(r"C:\Windows\Microsoft.NET\Framework64\v4.0.30319\csc.exe"),
    Path(r"C:\Windows\Microsoft.NET\Framework\v4.0.30319\csc.exe"),
]

ADDIN_PREFIX = "CourseDesignAI"


def find_csc() -> Path | None:
    env_p = os.environ.get("CSC_PATH")
    if env_p and Path(env_p).is_file():
        return Path(env_p)
    for p in CSC_CANDIDATES:
        if p.is_file():
            return p
    return None


def _scan_registry_revit() -> list[Path]:
    found: list[Path] = []
    if winreg is None:
        return found
    for hkey in (winreg.HKEY_LOCAL_MACHINE, winreg.HKEY_CURRENT_USER):
        try:
            with winreg.OpenKey(hkey, r"SOFTWARE\Autodesk\Revit") as k:
                i = 0
                while True:
                    try:
                        ver = winreg.EnumKey(k, i)
                        i += 1
                    except OSError:
                        break
                    try:
                        with winreg.OpenKey(k, ver) as vk:
                            for val in ("InstallLocation", "Location", "InstallationLocation"):
                                try:
                                    loc, _ = winreg.QueryValueEx(vk, val)
                                    cand = Path(str(loc)) / "RevitAPI.dll"
                                    if cand.is_file():
                                        found.append(cand.parent)
                                except OSError:
                                    pass
                    except OSError:
                        pass
        except OSError:
            pass
    return found


def find_revit_dir(explicit: str | None = None) -> Path | None:
    if explicit:
        p = Path(explicit)
        if p.is_file():
            p = p.parent
        if (p / "RevitAPI.dll").is_file():
            return p.resolve()

    if CONFIG_PATH.is_file():
        try:
            cfg = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
            rp = cfg.get("revit_path", "")
            if rp:
                p = Path(rp)
                p = p.parent if p.is_file() else p
                if (p / "RevitAPI.dll").is_file():
                    return p.resolve()
        except Exception:
            pass

    env_p = os.environ.get("REVIT_PATH")
    if env_p:
        p = Path(env_p)
        p = p.parent if p.is_file() else p
        if (p / "RevitAPI.dll").is_file():
            return p.resolve()

    reg_dirs = _scan_registry_revit()
    # Prefer Revit 2016 first, then any supported 2017-2020 install, before falling back to newer versions.
    for d in reg_dirs:
        if "2016" in str(d):
            return d.resolve()
    for d in reg_dirs:
        if any(y in str(d) for y in ("2017", "2018", "2019", "2020")):
            return d.resolve()
    if reg_dirs:
        return reg_dirs[0].resolve()

    for drv in ("C:", "D:", "E:", "F:"):
        if not Path(drv + "\\").exists():
            continue
        for y in ("2016", "2017", "2018", "2019", "2020"):
            for rel in (
                f"Program Files\\Autodesk\\Revit {y}",
                f"Autodesk\\Revit {y}",
                f"revit\\Revit {y}",
                f"Revit {y}",
            ):
                cand = Path(f"{drv}\\{rel}")
                if (cand / "RevitAPI.dll").is_file():
                    return cand.resolve()
    return None


def detect_revit_year(rdir: Path | None) -> str | None:
    if rdir is None:
        return None
    m = re.search(r"\b(20\d\d)\b", str(rdir))
    return m.group(1) if m else None


def resolve_target_year(year_arg: str, rdir: Path | None) -> str:
    if year_arg and year_arg.lower() != "auto":
        return str(year_arg)
    return detect_revit_year(rdir) or "2016"


def get_addins_dir(year: str = "2016") -> Path:
    appdata = os.environ.get("APPDATA") or str(Path.home() / "AppData" / "Roaming")
    return Path(appdata) / "Autodesk" / "Revit" / "Addins" / str(year)


def _decode_bytes(data: bytes) -> str:
    for enc in ("utf-8", "gbk", "cp936", "latin-1"):
        try:
            return data.decode(enc)
        except Exception:
            continue
    return data.decode("utf-8", errors="replace")


def _strip_cs_comments_and_strings(cs_text: str) -> str:
    """Remove C# line comments, block comments, and string/char literals before regex scanning."""
    pattern = re.compile(
        r"//[^\r\n]*|/\*.*?\*/|@\"(?:\"\"|[^\"])*\"|\"(?:\\.|[^\"\\])*\"|'(?:\\.|[^'\\])*'",
        re.DOTALL,
    )
    return pattern.sub(lambda m: " " if not m.group(0).startswith("//") else "\n", cs_text)


def detect_command_class(cs_text: str) -> str | None:
    """Detect `Namespace.ClassName` implementing `IExternalCommand` (ignoring comments/strings)."""
    cleaned = _strip_cs_comments_and_strings(cs_text)
    ns_match = re.search(r"\bnamespace\s+([A-Za-z_][A-Za-z0-9_.]*)", cleaned)
    cls_match = re.search(
        r"\bclass\s+([A-Za-z_][A-Za-z0-9_]*)\s*:[^{]*\bIExternalCommand\b",
        cleaned,
    )
    if not cls_match:
        return None
    cls_name = cls_match.group(1)
    return f"{ns_match.group(1)}.{cls_name}" if ns_match else cls_name


def compile_cs(
    cs_path: Path,
    out_dll: Path,
    *,
    revit_dir: Path | None = None,
    extra_refs: list[str] | None = None,
) -> dict[str, Any]:
    cs_path = cs_path.resolve()
    if not cs_path.is_file():
        return {"ok": False, "error": f"C# file not found: {cs_path}"}

    csc = find_csc()
    if csc is None:
        return {"ok": False, "error": "Windows built-in .NET 4 csc.exe not found."}

    rdir = revit_dir or find_revit_dir()
    if rdir is None:
        return {
            "ok": False,
            "error": "Revit installation directory containing RevitAPI.dll not found. Pass --revit-dir <dir>.",
        }

    api_dll = rdir / "RevitAPI.dll"
    ui_dll = rdir / "RevitAPIUI.dll"
    if not api_dll.is_file() or not ui_dll.is_file():
        return {"ok": False, "error": f"Missing RevitAPI.dll or RevitAPIUI.dll under {rdir}"}

    out_dll.parent.mkdir(parents=True, exist_ok=True)
    cmd = [
        str(csc),
        "/nologo",
        "/target:library",
        "/platform:x64",
        "/optimize+",
        "/utf8output",
        f"/out:{out_dll}",
        f"/r:{api_dll}",
        f"/r:{ui_dll}",
        "/r:System.dll",
        "/r:System.Core.dll",
        "/r:System.Xml.dll",
        "/r:System.Drawing.dll",
        "/r:System.Windows.Forms.dll",
    ]
    for ref in (extra_refs or []):
        if ref and str(ref).strip():
            cmd.append(f"/r:{str(ref).strip()}")
    cmd.append(str(cs_path))

    proc = subprocess.run(cmd, capture_output=True, timeout=60)
    stdout = _decode_bytes(proc.stdout).strip()
    stderr = _decode_bytes(proc.stderr).strip()
    ok = proc.returncode == 0 and out_dll.is_file() and out_dll.stat().st_size > 0

    cs_text = cs_path.read_text(encoding="utf-8", errors="replace")
    full_class = detect_command_class(cs_text)

    return {
        "ok": ok,
        "csc": str(csc),
        "revit_dir": str(rdir),
        "cs_file": str(cs_path),
        "dll_file": str(out_dll) if ok else "",
        "dll_bytes": out_dll.stat().st_size if ok else 0,
        "detected_command_class": full_class,
        "returncode": proc.returncode,
        "compiler_output": stdout,
        "compiler_stderr": stderr,
        "hint": (
            "Reminder: Windows built-in csc.exe uses C# 5 syntax (matching Revit 2016 .NET 4.5.2). "
            "Avoid C# 6+ syntax like $'...', => methods, ?. null-conditional, and avoid Revit 2021+ APIs like ForgeTypeId."
        ) if not ok else "",
    }


def cmd_check(revit_dir_arg: str | None, year: str) -> dict[str, Any]:
    csc = find_csc()
    rdir = find_revit_dir(revit_dir_arg)
    detected_year = detect_revit_year(rdir)
    resolved_year = resolve_target_year(year, rdir)
    supported_legacy = (detected_year in ("2016", "2017", "2018", "2019", "2020")) if detected_year else None
    addins_dir = get_addins_dir(resolved_year)
    warnings: list[str] = []
    if detected_year and int(detected_year) >= 2021:
        warnings.append(
            f"Detected Revit {detected_year}: legacy C# 5 / DisplayUnitType templates target Revit 2016-2020. "
            "Revit 2021+ changed unit/Floor APIs (ForgeTypeId, Floor.Create) and Revit 2025+ requires .NET 8."
        )
    return {
        "ok": bool(csc and rdir),
        "csc_exe": str(csc) if csc else "",
        "revit_dir": str(rdir) if rdir else "",
        "detected_year": detected_year or "",
        "target_year": resolved_year,
        "supported_2016_2020": supported_legacy,
        "revit_api_dll": str(rdir / "RevitAPI.dll") if rdir and (rdir / "RevitAPI.dll").is_file() else "",
        "revit_api_ui_dll": str(rdir / "RevitAPIUI.dll") if rdir and (rdir / "RevitAPIUI.dll").is_file() else "",
        "addins_dir": str(addins_dir),
        "addins_dir_exists": addins_dir.is_dir(),
        "ready_for_offline_compile": bool(csc and rdir),
        **({"warning": " | ".join(warnings)} if warnings else {}),
    }


def cmd_compile_verify(cs_file: Path, revit_dir_arg: str | None) -> dict[str, Any]:
    rdir = find_revit_dir(revit_dir_arg)
    with tempfile.TemporaryDirectory(prefix="revit2016_verify_") as td:
        tmp_dll = Path(td) / f"{cs_file.stem}.dll"
        res = compile_cs(cs_file, tmp_dll, revit_dir=rdir)
        res["mode"] = "compile-verify (temporary DLL cleaned up)"
        return res


def cmd_install_addin(
    cs_file: Path,
    *,
    name: str,
    full_class: str | None,
    year: str,
    revit_dir_arg: str | None,
) -> dict[str, Any]:
    rdir = find_revit_dir(revit_dir_arg)
    resolved_year = resolve_target_year(year, rdir)
    addins_dir = get_addins_dir(resolved_year)
    bin_dir = addins_dir / f"{ADDIN_PREFIX}_bin"
    bin_dir.mkdir(parents=True, exist_ok=True)

    # Clean up old unlocked DLLs
    for old in bin_dir.glob(f"{ADDIN_PREFIX}_*.dll"):
        try:
            old.unlink()
        except OSError:
            pass

    stamp = int(time.time())
    dll_path = bin_dir / f"{ADDIN_PREFIX}_{stamp}.dll"
    res = compile_cs(cs_file, dll_path, revit_dir=rdir)
    if not res["ok"]:
        return res

    target_class = full_class or res.get("detected_command_class")
    if not target_class:
        return {
            "ok": False,
            "error": (
                "Compiled OK, but could not auto-detect a class implementing `IExternalCommand`. "
                "Ensure your class implements `IExternalCommand` or pass `--class Namespace.ClassName`."
            ),
        }

    addin_id = str(uuid.uuid5(uuid.NAMESPACE_DNS, f"course-design-ai.{target_class}.{resolved_year}")).upper()
    e_name = xml_escape(str(name))
    e_dll = xml_escape(str(dll_path))
    e_class = xml_escape(str(target_class))
    e_year = xml_escape(str(resolved_year))
    manifest_xml = f"""<?xml version="1.0" encoding="utf-8"?>
<RevitAddIns>
  <AddIn Type="Command">
    <Name>{e_name}</Name>
    <Assembly>{e_dll}</Assembly>
    <AddInId>{addin_id}</AddInId>
    <FullClassName>{e_class}</FullClassName>
    <Text>{e_name}</Text>
    <Description>Auto-compiled Revit {e_year} engineering modeling command</Description>
    <VendorId>CDAI</VendorId>
    <VendorDescription>Deterministic Modeling Command</VendorDescription>
  </AddIn>
</RevitAddIns>
"""
    manifest_path = addins_dir / f"{ADDIN_PREFIX}.addin"
    # Use UTF-8 with BOM (utf-8-sig) so Revit 2016-2020 on Chinese Windows does not misread UTF-8 as GBK.
    manifest_path.write_text(manifest_xml, encoding="utf-8-sig")

    warnings: list[str] = []
    detected_year = detect_revit_year(rdir)
    if detected_year and detected_year != resolved_year:
        warnings.append(
            f"Detected Revit directory '{rdir}' (year {detected_year}) does not match target addin year '{resolved_year}'. Pass --year to match."
        )
    if detected_year and int(detected_year) >= 2021:
        warnings.append(
            f"Revit {detected_year} is outside the tested 2016-2020 legacy API scope (ForgeTypeId / Floor.Create / .NET 8)."
        )
    if any(ord(ch) > 127 for ch in str(name)):
        warnings.append(
            "Non-ASCII characters detected in --name; manifest was written with UTF-8 BOM (utf-8-sig), "
            "but an ASCII --name is recommended if Revit displays garbled External Tools text."
        )

    return {
        **res,
        "installed": True,
        "target_year": resolved_year,
        "manifest_path": str(manifest_path),
        "addin_text": name,
        "full_class_name": target_class,
        "next_step": f"Open (or restart) Revit {resolved_year} -> Add-Ins -> External Tools -> '{name}' to run directly.",
        **({"warning": " | ".join(warnings)} if warnings else {}),
    }


def cmd_uninstall_addin(year: str) -> dict[str, Any]:
    addins_dir = get_addins_dir(year)
    manifest_path = addins_dir / f"{ADDIN_PREFIX}.addin"
    bin_dir = addins_dir / f"{ADDIN_PREFIX}_bin"
    removed: list[str] = []
    if manifest_path.is_file():
        manifest_path.unlink()
        removed.append(str(manifest_path))
    if bin_dir.is_dir():
        for f in bin_dir.glob("*"):
            try:
                f.unlink()
                removed.append(str(f))
            except OSError:
                pass
        try:
            bin_dir.rmdir()
        except OSError:
            pass
    return {"ok": True, "removed": removed}


def main() -> int:
    parser = argparse.ArgumentParser(description="Revit 2016 offline C# compiler verifier & addin installer")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_chk = sub.add_parser("check")
    p_chk.add_argument("--revit-dir", default=None)
    p_chk.add_argument("--year", default="auto", help="Target Revit Addins year (default: auto-detect, fallback 2016)")

    p_ver = sub.add_parser("compile-verify")
    p_ver.add_argument("--cs", required=True)
    p_ver.add_argument("--revit-dir", default=None)

    p_ins = sub.add_parser("install-addin")
    p_ins.add_argument("--cs", required=True)
    p_ins.add_argument("--name", default="CourseDesignAI Build")
    p_ins.add_argument("--class", dest="cls_name", default=None)
    p_ins.add_argument("--year", default="auto", help="Target Revit Addins year (default: auto-detect, fallback 2016)")
    p_ins.add_argument("--revit-dir", default=None)

    p_uni = sub.add_parser("uninstall-addin")
    p_uni.add_argument("--year", default="2016")

    p_smk = sub.add_parser("smoke-test")
    p_smk.add_argument("--revit-dir", default=None)

    args = parser.parse_args()
    if args.cmd == "check":
        res = cmd_check(args.revit_dir, args.year)
    elif args.cmd == "compile-verify":
        res = cmd_compile_verify(Path(args.cs), args.revit_dir)
    elif args.cmd == "install-addin":
        res = cmd_install_addin(
            Path(args.cs),
            name=args.name,
            full_class=args.cls_name,
            year=args.year,
            revit_dir_arg=args.revit_dir,
        )
    elif args.cmd == "uninstall-addin":
        res = cmd_uninstall_addin(args.year)
    elif args.cmd == "smoke-test":
        smoke_cs = KIT_ROOT / "examples" / "revit2016_smoke_cmd.cs"
        if not smoke_cs.is_file():
            res = {"ok": False, "error": f"Smoke test file not found: {smoke_cs}"}
        else:
            res = cmd_compile_verify(smoke_cs, args.revit_dir)
    else:
        res = {"ok": False, "error": f"Unknown command: {args.cmd}"}

    print(json.dumps(res, ensure_ascii=False, indent=2))
    return 0 if res.get("ok") else 1


if __name__ == "__main__":
    raise SystemExit(main())
