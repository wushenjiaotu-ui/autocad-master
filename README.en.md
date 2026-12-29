# AutoCAD Master

[简体中文](README.md) | [English](README.en.md)

**Deterministic AutoCAD / DXF engineering drafting, GB code verification, DRC auditing, and native Word OMML calculation-book toolkit & AI Agent Skill.**

> Built in **Google Antigravity** with **Gemini 4 Neon**.

![21m Steel Roof Truss A3L Drawing v3](docs/truss_showcase_v3.png)

## Highlights

- **Single Source of Truth (`spec.json`)**: Drives `.dxf/.dwg` drawings, gusset details, member schedules, and `.docx` calculation books simultaneously with zero fake dimension overrides.
- **Structural Verification**: `anaStruct` 2D FEM checks, triple-source verified GB 50017-2017 Appendix D buckling tables (`data/gb50017_buckling.json`, 953 cells cross-checked against Table D.0.5 formulas), and closed-form angle section integration for GB/T 706-2016.
- **`STRtree` Collision Avoidance & DRC**: Automatic non-overlapping label placement (`cad_layout_helper.py`) and spatial text-vs-line collision auditing, duplicate/zero-length/self-intersection checks, and dimension override verification (`cad_bridge.py inspect`).
- **Native AutoCAD Core Console (`accoreconsole.exe`)**: Headless DXF ↔ DWG conversion, `.scr` batch automation, and native `-PLOT` vector PDF generation (with `pymupdf` PNG export). Supports auto-discovery, `--accore`, or `AUTOCAD_CORE_CONSOLE`.
- **Editable Word Equations (OMML)**: Converts LaTeX expressions to native editable Word equations via `latex2mathml` + `MML2OMML.XSL` + `python-docx`.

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

## Attributions & Disclaimer

- `scripts/section_properties/` is vendored from [`ulmewix/Steel_Section_Database`](https://github.com/ulmewix/Steel_Section_Database) (MIT License).
- GB 50017-2017 Appendix D buckling data in `data/gb50017_buckling.json` is extracted from [`yuluo554/steel-design-checker`](https://github.com/yuluo554/steel-design-checker) (MIT License).
- **Disclaimer**: Intended for learning, coursework, and drafting verification assistance. Always verify final construction drawings and calculations against official national standards and qualified engineering review.

## License

[MIT](LICENSE)
