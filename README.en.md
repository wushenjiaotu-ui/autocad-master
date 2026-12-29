# AutoCAD Master

[简体中文](README.md) | [English](README.en.md)

**Deterministic AutoCAD 2016–2026 / DXF engineering drafting, Revit 2016–2020 offline C# 5 compile-verify & addin deployment, GB 50017 steel / GB 50010 RC verification, DRC auditing, and Office/WPS-compatible native Word OMML calculation-book toolkit & DSH Skill Bundle.**

> Built in **Google Antigravity** with **Gemini 4 Neon**.

![21m Steel Roof Truss A3L Drawing v3](docs/truss_showcase_v3.png)

## Highlights

- **Single Source of Truth (`spec.json`)**: Drives `.dxf/.dwg` drawings, gusset details, member schedules, and `.docx` calculation books simultaneously with zero fake dimension overrides.
- **Structural Verification**: `anaStruct` 2D FEM checks, triple-source verified GB 50017-2017 Appendix D buckling tables (`data/gb50017_buckling.json`, 953 cells cross-checked against Table D.0.5 formulas), and closed-form angle section integration for GB/T 706-2016.
- **`STRtree` Collision Avoidance & DRC**: Automatic non-overlapping label placement (`cad_layout_helper.py`) and spatial text-vs-line collision auditing, duplicate/zero-length/self-intersection checks, and dimension override verification (`cad_bridge.py inspect`).
- **Revit 2016 Offline C# 5 Verification & One-Click Add-In (`v3.1.0`)**: `scripts/revit2016_bridge.py` invokes Windows' built-in `.NET 4 csc.exe` (no Visual Studio needed) against local `RevitAPI.dll` / `RevitAPIUI.dll` to compile-verify AI-generated commands (`compile-verify`, `smoke-test`) and deploy one-click External Tools (`install-addin`, `uninstall-addin`). Includes `examples/revit2016_smoke_cmd.cs` and `references/revit-2016-automation.md`.
- **GB 50010-2010(2015) RC Beam Helper (`v3.1.0`)**: `scripts/gb50010_helper.py` provides deterministic rectangular beam flexure, shear, spacing, and single-row rebar suggestion checks with input validation guards.
- **Environment Auto-Discovery (`v3.1.0`)**: `scripts/check_env.py` scans Python packages, AutoCAD 2016–2026 (including localized Windows Registry subkeys), Revit 2016–2025, and `MML2OMML.XSL`, optionally saving `env_config.json`.
- **Native AutoCAD Core Console (`accoreconsole.exe`)**: Headless DXF ↔ DWG conversion, `.scr` batch automation, and native `-PLOT` vector PDF generation with automatic zh-CN `毫米` / en-US `MM` paper-name fallback (supports `env_config.json`, `AUTOCAD_CORE_CONSOLE`, `ACCORE_PATH`, `--accore`, Registry, and drive auto-discovery).
- **Editable Word Equations (OMML, Office & WPS)**: Converts LaTeX expressions via `MML2OMML.XSL` when Microsoft Office is installed, or falls back to pure-Python `mathml2omml` on Office-free / WPS systems.

## Compatibility Matrix

| Tool | Supported Range | Verified | Notes |
| :--- | :--- | :--- | :--- |
| **AutoCAD** | **`2016–2026`** | **`2018`, `2025` hardware-tested** | Pure `.dxf` / DRC / render / OMML require no AutoCAD. Bilingual `毫米`/`MM` PDF fallback. Use `--version 2013` when linking DWG into Revit `2016–2017`. |
| **Revit** | **`2016–2020`** | **`2016` end-to-end; `2020` real `RevitAPI.dll` offline compile verified** | Uses built-in `.NET 4 / C# 5` `csc.exe` + legacy `DisplayUnitType` / `NewFloor` APIs. `install-addin --year auto` detects the target version. |
| **Revit `2021+`** | **Not supported yet** | — | `2021+` switched to `ForgeTypeId`/`UnitTypeId`, `2022+` to `Floor.Create`, and `2025+` to `.NET 8` (incompatible with built-in `.NET 4 csc.exe`). |
| **Word / WPS** | Office 2015/2016+ / WPS | Office `MML2OMML.XSL` verified | Falls back to pure-Python `mathml2omml` when Office is absent. |

## What's New & Fixed in v3.1.2

- Updated compatibility scope to **AutoCAD `2016–2026`** (`2018`/`2025` tested) and **Revit `2016–2020`** (`2016` end-to-end + `2020` real `RevitAPI.dll` compile-verify & full API-surface compile passed; `2021+` explicitly out of scope).
- `revit2016_bridge.py`: added `--year auto` target year inference, prioritized `2016–2020` installs over newer versions, added `X:\revit\Revit YYYY\` disk discovery, switched default addin name to ASCII `CourseDesignAI Build`, and warned on `2021+` installs.
- `check_env.py`: added `X:\revit\Revit YYYY\Revit.exe` discovery pattern.

## What's New & Fixed in v3.1.1

- **`docx_math_helper.py`**: Added `add_figure(doc, image_path, width_cm=14.0, caption=None)` using single line spacing (`line_spacing = 1.0`) so embedded images are not clipped by `Normal`'s fixed `22 pt` line spacing.
- **`revit2016_bridge.py`**: Writes `.addin` manifests as UTF-8 BOM (`utf-8-sig`) to prevent mojibake in Chinese Revit 2016 and warns when `--name` contains non-ASCII characters (recommending ASCII tool names).
- **`references/revit-2016-automation.md`**: Added Section 4 covering 6 real-world Revit 2016 pitfalls (`RoomTagType` via `FamilySymbol`/`OST_RoomTags`, `IList<FailureMessageAccessor>`, `plan.Scale = 50`, `INSTANCE_SILL_HEIGHT_PARAM`, `ExportImage` filename prefix handling, and `.addin` encoding).
- **`SKILL.md`**: Documented the exact `make_double_angle(single, gusset_gap_mm=10.0, arrangement="auto")` signature, `add_figure()`, helper-first workflow reminders, and `SimSun` minus/subscript font tips.

## What's New & Fixed in v3.1.0

### Added
- Integrated **Revit 2016** offline C# 5 compile verifier & External Tool addin installer (`scripts/revit2016_bridge.py`, `examples/revit2016_smoke_cmd.cs`, `references/revit-2016-automation.md`).
- Added **`scripts/gb50010_helper.py`** for GB 50010-2010(2015) RC beam flexural/shear checks and rebar recommendations.
- Added **`scripts/check_env.py`** for cross-machine AutoCAD/Revit/Office/Python environment discovery.
- Upgraded **`scripts/cad_bridge.py`**: Windows Registry auto-scan (including localized subkeys), `LWPOLYLINE`/`CIRCLE`/`ARC` inclusion in `STRtree` collision auditing, `--ascii-map` 60×20 text-AI layout view, bilingual `毫米`/`MM` PDF paper fallback, and removal of hardcoded `/l zh-CN`.
- Upgraded **`scripts/docx_math_helper.py`**: pure-Python `mathml2omml` fallback and `MML2OMML_XSL`/`env_config.json` lookup.
- Expanded **`references/gb-structural-standards.md`** (building/road/municipal standards) and added **`references/opensource-ecosystem.md`**.

### Fixed & Hardened
- **`revit2016_bridge.py`**: XML-escaped `.addin` manifest fields (`xml.sax.saxutils.escape`) to prevent broken manifests when names/paths contain `&`, `<`, or `>`; stripped C# comments and string literals before `IExternalCommand` regex detection; filtered blank `extra_refs`, added missing smoke-test guard, and warned on Revit folder year vs `--year` mismatch.
- **`references/revit-2016-automation.md`**: replaced C# 6 expression-bodied sample (`=>`) with valid C# 5 block syntax compatible with built-in `csc.exe`, and documented `revit2016_bridge.py` as the primary zero-VS workflow.
- **`gb50010_helper.py`**: added validation guards for unsupported grades, negative forces, invalid geometry/spacing, and `As_req == 0` division edge cases.
- **Backward compatibility**: preserved `AUTOCAD_CORE_CONSOLE` + `ACCORE_PATH`, `CAD_TMP_DIR`, and `docx_math_helper.py` `init_usc_doc`/`add_usc_heading` aliases; bundled `examples/revit2016_smoke_cmd.cs` inside the DSH package so `smoke-test` works immediately after plugin install.

## Quick Start

```bash
python -m venv .venv
pip install -r requirements.txt

# Generate a GB A3L structural base drawing (no AutoCAD needed)
python scripts/cad_bridge.py new-gb --sheet A3L --std struct --title "Truss Demo" --dwg-no "S-01" --out output/base.dxf

# Run full DRC audit
python scripts/cad_bridge.py inspect output/base.dxf

# Render high-DPI preview PNG
python scripts/cad_bridge.py render --in output/base.dxf --out output/preview.png --dpi 220

# Convert DXF <-> DWG and plot vector PDF (requires local AutoCAD accoreconsole.exe)
python scripts/cad_bridge.py convert --in output/base.dxf --out output/base.dwg --version 2018
python scripts/cad_bridge.py plot-pdf --in output/base.dwg --out output/base.pdf --sheet A3L --layout Model --ctb monochrome.ctb --scale 1=1
```

## Example: 21m Steel Roof Truss (`examples/truss-showcase/`)

```bash
cd examples/truss-showcase
python calc_truss_spec_v3.py
python draw_truss_a3_v3.py
python build_calc_excerpt_v3.py
```

## Using as an AI Agent Skill / DSH Plugin

This repository is also a **zero-dependency DeepSeek Harness (DSH) Skill Bundle plugin** (`package.json` + `cordis.patch.yml` + `lib/index.js`). On load, it syncs `autocad-master` into `~/.dsh/skills/autocad-master/` automatically while skipping any unmanaged user-created folder.

### Option 1: One-click DSH Plugin Install (Recommended)

```bash
# Install the pre-packed GitHub Release tarball
dsh plugin add https://github.com/wushenjiaotu-ui/autocad-master/releases/download/v3.1.2/dsh-autocad-master-3.1.2.tgz

# Or install directly from GitHub
dsh plugin add github:wushenjiaotu-ui/autocad-master

# For the desktop profile specifically:
# dsh plugin --profile desktop add https://github.com/wushenjiaotu-ui/autocad-master/releases/download/v3.1.2/dsh-autocad-master-3.1.2.tgz
```

### Option 2: Manual Skill Directory

Copy this repository into `~/.dsh/skills/autocad-master/` for **DeepSeek Harness (DSH)**, or the equivalent `skills/autocad-master/` directory for Google Antigravity, Claude Code, Codex, or any `SKILL.md`-compatible agent.

## Attributions & Open-Source References

### Directly Referenced Code / Data
- [`ulmewix/Steel_Section_Database`](https://github.com/ulmewix/Steel_Section_Database) (MIT License) — closed-form line/arc section-property integrator vendored in `scripts/section_properties/` (`LICENSE.Steel_Section_Database` preserved).
- [`yuluo554/steel-design-checker`](https://github.com/yuluo554/steel-design-checker) (MIT License) — triple-source verified GB 50017-2017 Appendix D buckling tables (`data/gb50017_buckling.json`) and design-note audit rules.

### Core Open-Source Dependencies
- [`mozman/ezdxf`](https://github.com/mozman/ezdxf) (MIT) · [`shapely/shapely`](https://github.com/shapely/shapely) (BSD-3-Clause) · [`anastruct/anaStruct`](https://github.com/anastruct/anaStruct) (LGPL-3.0-or-later) · [`robbievanleeuwen/concrete-properties`](https://github.com/robbievanleeuwen/concrete-properties) (MIT, optional) · [`pymupdf/PyMuPDF`](https://github.com/pymupdf/PyMuPDF) (AGPL-3.0 / Commercial) · [`python-openxml/python-docx`](https://github.com/python-openxml/python-docx) (MIT) · [`roniemartinez/latex2mathml`](https://github.com/roniemartinez/latex2mathml) (MIT) · `mathml2omml` (MIT, optional WPS fallback).

- **Disclaimer**: Intended for learning, coursework, and drafting verification assistance. Always verify final construction drawings and calculations against official national standards and qualified engineering review.

## License

[MIT](LICENSE)
