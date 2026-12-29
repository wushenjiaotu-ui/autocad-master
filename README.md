# AutoCAD Master

[简体中文](README.md) | [English](README.en.md)

**高精度、高确定性的 AutoCAD / DXF 国标工程制图、结构验算与计算书联动 Skill / 工具包。**

> 本项目基于 **Google Antigravity** 平台，由 **Gemini 4 Neon** 协作完成设计与构建。

核心理念：**严禁靠截图点鼠标画工程图，严禁手改尺寸文字凑假标注。** 所有几何、图层、国标标注、构件内力、稳定系数、节点焊缝与 Word 公式计算书均由同一份 `spec.json` 参数真源驱动，并经 **自动 DRC 审计 + AutoCAD 原生内核转换/出图 + 高清渲染目检** 闭环验收。

![21m 简支梯形钢屋架施工图样张 v3（AutoCAD 原生矢量 PDF 导出）](docs/truss_showcase_v3.png)

---

## 核心能力

- **唯一真源参数化建模（Single Source of Truth）**：`spec.json` 同时驱动施工图 `.dxf/.dwg`、材料验算表、节点大样与 Word 计算书，杜绝“图、表、书不一致”。
- **结构力学与国标验算闭环**：
  - `anaStruct` 2D 有限元交叉校验（全跨/半跨线性叠加与静力平衡误差校验）；
  - **GB 50017-2017 附录 D**：953 格三源核实稳定系数表 + 表 D.0.5 解析公式双校验（表/式偏差 `≤ 0.001`）+ 钢结构设计说明自动化核查；
  - **GB/T 706-2016 闭式截面积分引擎**：基于精确圆弧/直线轮廓积分计算角钢/双角钢截面特性（与国标型钢表误差 `0.03%–0.6%`）；
  - 可选联动 `concreteproperties` 进行钢筋混凝土截面弯矩/开裂刚度验算。
- **`shapely.strtree.STRtree` 自动避线与 DRC 审计**：
  - `cad_layout_helper.py` 自动为文字标注寻找无碰撞位置；
  - `cad_bridge.py inspect` 检测零长线、重线、未闭合多段线、自相交、假标注（`DIMENSION` 文字硬覆盖）、文字重叠、文字压线与 CJK 字体缺失。
- **AutoCAD 无界面真内核（`accoreconsole.exe`）**：
  - 原生 DXF ↔ DWG 双向转换与 `.scr` 批处理；
  - 原生 `-PLOT` 调用 `DWG To PDF.pc3` + `.ctb` 输出真 1:1 矢量 PDF（支持中文版 AutoCAD `毫米` 纸张名），配合 `pymupdf` 同步导出高清预览 PNG。
- **原生可编辑 Word 公式计算书（OMML）**：
  - `docx_math_helper.py` 基于 `latex2mathml` + `MML2OMML.XSL` + `python-docx`，直接输出 Word 内可双击编辑的原生数学公式与规范化计算书。

---

## 目录结构

```text
autocad-master/
├── SKILL.md                          # AI Agent Skill 入口指引
├── data/
│   └── gb50017_buckling.json         # GB 50017-2017 附录 D 三源核实稳定系数数据
├── references/
│   ├── gb-standards.md               # 国标机械制图速查
│   ├── gb-structural-standards.md    # 国标建筑/结构制图与 DRC 契约
│   └── gb50017-checker.md            # GB 50017 验算溯源、EN 10056 vs GB/T 706 对比说明
├── scripts/
│   ├── cad_bridge.py                 # 建国标底图 / DRC 审计 / 原生转换 / -PLOT PDF / 高清渲染
│   ├── cad_layout_helper.py          # STRtree 标签自动避线避字布局器
│   ├── gb50017_helper.py             # 附录 D 查表/公式双核与设计说明审计
│   ├── steel_section_helper.py       # GB/T 706-2016 角钢/双角钢精确计算
│   ├── docx_math_helper.py           # LaTeX -> 原生 Word OMML 公式与计算书排版
│   └── section_properties/           # 闭式圆弧/直线截面属性积分核心（MIT）
├── examples/
│   └── truss-showcase/               # 21m 简支梯形钢屋架全链路示例（含成图与 spec_v3.json）
└── docs/
    └── truss_showcase_v3.png         # 示例效果图
```

---

## 快速开始

### 1. 安装依赖

```bash
python -m venv .venv
# Windows PowerShell:
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
```

### 2. 环境配置（可选，均支持自动探测）

- **AutoCAD `accoreconsole.exe`**（仅 `.dwg` 转换与原生 `-PLOT` PDF 需要；纯 `.dxf` 建模与审计无需安装 AutoCAD）：
  - 脚本会自动扫描常见 `C:/D:/E:` 盘 AutoCAD 2022–2026 安装路径与 `PATH`；
  - 也可设置环境变量 `AUTOCAD_CORE_CONSOLE` 或通过命令行参数 `--accore <路径>` 显式指定。
- **临时目录**：默认使用系统临时目录，可通过 `CAD_TMP_DIR` 覆盖。
- **Word OMML 公式转换**：需本机安装 Microsoft Office（自动查找 `MML2OMML.XSL`）。

### 3. CLI 速查

```powershell
# 1. 创建国标 A3L 结构底图（--std mech 机械 | struct 建筑结构）
python .\scripts\cad_bridge.py new-gb --sheet A3L --std struct --scale 1 --title "钢屋架施工图" --dwg-no "S-01" --out ".\output\base.dxf"

# 2. 全面 DRC 审计（支持 .dxf 与 .dwg，含 STRtree 压线检测与假标注检查）
python .\scripts\cad_bridge.py inspect ".\output\base.dxf"

# 3. 经 AutoCAD 原生内核转 .dwg
python .\scripts\cad_bridge.py convert --in ".\output\base.dxf" --out ".\output\base.dwg" --version 2018

# 4. 原生 -PLOT 打印 1:1 矢量 PDF 并导出高清 PNG
python .\scripts\cad_bridge.py plot-pdf --in ".\output\base.dwg" --out ".\output\base.pdf" --sheet A3L --layout Model --ctb monochrome.ctb --scale 1=1 --png-out ".\output\base_pdf.png" --dpi 220

# 5. 纯 Python 高清预览渲染（无需 AutoCAD）
python .\scripts\cad_bridge.py render --in ".\output\base.dxf" --out ".\output\preview.png" --dpi 220
```

### 4. 运行 21m 钢屋架完整示例

```powershell
cd examples\truss-showcase
python calc_truss_spec_v3.py
python draw_truss_a3_v3.py
python build_calc_excerpt_v3.py
```

示例包含：
- `anaStruct` 有限元叠加校验（平衡误差 `0.0 kN`）
- 45/45 杆件 GB 50017 强度、稳定与长细比全检通过（`max(σ/f) = 0.94`，表/式差 `≤ 0.000689`）
- B4 / T7 双节点 `shapely` 碰撞与净距体检（`25.0 mm / 16.0 mm`）
- `STRtree` 自动避线（`warnings_count: 0`, `text_line_collisions: 0`, `text_overlaps: 0`）
- 原生 Word OMML 公式计算书（5 条可编辑公式 + 焊缝/材料全表 + 嵌入图）

---

## 作为 AI Agent Skill 使用

将仓库目录放入支持 `SKILL.md` 的 Agent Skills 目录（如 Antigravity / Claude Code / Codex 的 `skills/autocad-master/`）即可自动触发。

---

## 致谢与工程合规说明

- `scripts/section_properties/` 源自 [`ulmewix/Steel_Section_Database`](https://github.com/ulmewix/Steel_Section_Database)（MIT License），保留原始许可证文件 [`LICENSE.Steel_Section_Database`](scripts/section_properties/LICENSE.Steel_Section_Database)。
- `data/gb50017_buckling.json` 中的 GB 50017-2017 附录 D 三源核实稳定系数数据参考自 [`yuluo554/steel-design-checker`](https://github.com/yuluo554/steel-design-checker)（MIT License）。详见 [`references/gb50017-checker.md`](references/gb50017-checker.md)。
- **重要免责声明**：本工具包用于工程学习、课程设计与辅助制图校验。上游型钢数据与规范条文涉及多版本差异，正式施工图与签审计算书**必须**由注册工程师对照现行有效国家标准全文及官方型钢表人工复核。

## License

[MIT](LICENSE)

---

## English Overview

> Full English documentation: [README.en.md](README.en.md)

**AutoCAD Master** is a deterministic AutoCAD / DXF engineering drafting, GB structural verification, DRC auditing, and native Word OMML calculation-book toolkit & AI Agent Skill.

> Built in **Google Antigravity** with **Gemini 4 Neon**.

- **Single Source of Truth (`spec.json`)**: Drives `.dxf/.dwg` drawings, gusset node details, member schedules, and editable `.docx` calculation books in sync — zero fake dimension overrides.
- **Structural Verification**: `anaStruct` 2D FEM checks, triple-source verified GB 50017-2017 Appendix D buckling tables (`data/gb50017_buckling.json`, cross-checked against Table D.0.5 formulas), and closed-form angle section integration for GB/T 706-2016.
- **`STRtree` Collision Avoidance & DRC**: Automatic non-overlapping label placement (`scripts/cad_layout_helper.py`) and spatial text-vs-line collision auditing (`scripts/cad_bridge.py inspect`).
- **Native AutoCAD Core Console (`accoreconsole.exe`)**: Headless DXF ↔ DWG conversion and native `-PLOT` vector PDF output (with `pymupdf` PNG preview rendering); supports auto-discovery, `--accore`, or `AUTOCAD_CORE_CONSOLE`.
- **Native Word Equations (OMML)**: LaTeX-to-OMML conversion via `latex2mathml` + `MML2OMML.XSL` + `python-docx`.

Quick start: `pip install -r requirements.txt`, then run `python examples/truss-showcase/calc_truss_spec_v3.py`, `draw_truss_a3_v3.py`, and `build_calc_excerpt_v3.py`.

Third-party attributions: `scripts/section_properties/` (`ulmewix/Steel_Section_Database`, MIT) and `data/gb50017_buckling.json` (`yuluo554/steel-design-checker`, MIT). Intended for learning, coursework, and drafting verification assistance — always verify final deliverables against official national standards and qualified engineering review.

