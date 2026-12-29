---
name: autocad-master
description: 高精度、高确定性的 AutoCAD / DXF 工程制图、审图修复与国标出图技能。使用 Python ezdxf/shapely/anaStruct 参数化精确建模与结构验算 + AutoCAD accoreconsole.exe 原生内核转换与批处理 + 拓扑/比例/假标注/文字碰撞审计 + 高清预览目检闭环 + 原生 Word 公式计算书联动。凡涉及画 2D 工程图、机械零件图、钢结构/混凝土施工图、修改或检查 .dwg/.dxf 图纸时使用。
---

# AutoCAD Master（高精度确定性 CAD 工程师）

核心铁律：**严禁靠截图点鼠标画工程图，严禁手改尺寸文字凑假标注**。所有几何、图层、公差标注、结构内力与计算书必须走「`spec.json` 同源参数化 + `anaStruct` 力学验算 + 原生 AutoCAD 2025 内核 + 自动 DRC 审计 + 渲染目检闭环」。

## 本机环境基准
- **Python 引擎**：Python 3.11+ 虚拟环境（建议含 `ezdxf`、`shapely`、`anastruct`、`concreteproperties`、`sectionproperties`、`pymupdf`、`scipy`、`numpy`、`matplotlib`、`pillow`、`fonttools`、`python-docx`、`latex2mathml`、`lxml`）
- **AutoCAD 2025 无界面真内核**：`accoreconsole.exe`（支持环境变量 `AUTOCAD_CORE_CONSOLE` 或 `--accore` 指定）（支持 DWG/DXF 互转与 `-PLOT` 原生 `DWG To PDF.pc3` + `.ctb` 矢量 PDF 打印）
- **Office 公式转换表**：`C:\Program Files\Microsoft Office\root\Office16\MML2OMML.XSL`
- **工具脚本**：
  - `scripts/cad_bridge.py`（建底图 / 含 `STRtree` 压线审计 / 原生转换 / `-PLOT` 矢量 PDF + `pymupdf` 出图 / `CleanCJKBackend` 高清渲染）
  - `scripts/cad_layout_helper.py`（基于 `shapely.strtree.STRtree` 的参数化标签自动避线/避字布局器）
  - `scripts/gb50017_helper.py` + `data/gb50017_buckling.json`（GB 50017-2017 附录 D 稳定系数 953 格三源核实表 + 表 D.0.5 公式交叉校验 + 钢结构设计说明 7 项核查）
  - `scripts/steel_section_helper.py` + `scripts/section_properties/`（MIT 闭式圆弧/直线积分截面引擎 + 国标 GB/T 706-2016 常用角钢/双角钢精确计算）
  - `scripts/docx_math_helper.py`（LaTeX → 原生可编辑 Word OMML 公式 + 通用工程计算书排版）
- **规范速查**：
  - 机械制图：`references/gb-standards.md`
  - 建筑/结构制图、多比例 A3、钢屋架/混凝土课设 DRC 契约：`references/gb-structural-standards.md`
  - GB 50017 验算溯源、EN 10056 vs GB/T 706 对比与 `concrete-properties` 用法：`references/gb50017-checker.md`

## 标准六步工程制图闭环

1. **先锁需求、模板与唯一真源 `spec.json`**
   - 确认图幅/比例（如 `A3L` 多比例视口）、规范版本、单位（毫米 `mm`）、老师提供的模板（若有则优先继承）。
   - 涉及结构/力学计算时，先用 `anastruct` 与解析法/图解法双路径交叉验算，冻结写入 `spec.json`（驱动图纸 + 材料表/钢筋表 + Word 计算书三端同步）。
2. **建国标底图与参数化脚本**
   - 机械用 `new-gb --std mech`，建筑/结构用 `new-gb --std struct`（已自动写入 `simsun.ttc` 扩展字体族元数据，防止 AutoCAD 原生字体回退丢失）。
   - 所有坐标由 `spec.json` 推导；严禁用文本硬覆盖尺寸值。
3. **几何 / 标注 / 比例 / 文字自动 DRC 审计（必跑）**
   - 跑 `cad_bridge.py inspect <file>`：
     - **阻断门（必须清零）**：`zero_length_lines`、`duplicate_lines`、`unclosed_near_polylines`、`self_intersections`、`dimension_override_mismatches`、`dxf_audit_errors`，且 `units_mm_ok == true`。
     - **警告复核门**：逐项检查 `near_miss_gaps`、`text_overlaps`、`text_line_collisions`（`STRtree` 检测文字压杆件/引线/尺寸延伸线）、`text_issues`（乱码/`??`/缺 CJK 扩展字体族）和 `viewport_scales`。
   - 结构课设另加 `shapely` 节点板包容/净距/钢筋保护层校验。
4. **过 AutoCAD 2025 真内核转原生 `.dwg`**
   - 跑 `cad_bridge.py convert --in <a.dxf> --out <a.dwg>`（或执行 `.scr`），并支持回转验收；修改现成 `.dwg` 时必须保留原件备份。
5. **高清出图并亲自目检（查压字/撞线/越界/符号）**
   - 跑 `cad_bridge.py render --in <a.dxf> --out <a_preview.png> --dpi 220`（多视口 A3 布局加 `--layout <name>`）。
   - **必须**用 `read_file` 亲眼查看渲染出的 PNG，发现任何重叠、压字、越界或比例异常立即回炉重跑！
6. **同源计算书与干净交付**
   - 若含计算书，调用 `scripts/docx_math_helper.py` 输出原生 OMML 公式 `.docx`，与材料表/图纸编号逐项核对。
   - 交付 `.dwg` + `.dxf` + 高清 `.png` + 生成脚本/JSON + 计算书（如有），简明列出关键校验指标。

## CLI 速查

```powershell
$py = "python"
$br = ".\scripts\cad_bridge.py"

# 1. 创建底图（--std mech 机械 | --std struct 建筑结构；A4L | A4P | A3L | A2L | A1L）
& $py $br new-gb --sheet A3L --std struct --scale 1 --title "钢屋架施工图" --dwg-no "S-01" --out "./output/base.dxf"

# 2. 全面 DRC 审计（支持 .dxf 与 .dwg）
& $py $br inspect "./output/drawing.dwg"

# 3. AutoCAD 2025 原生内核双向转换（.dxf <-> .dwg）
& $py $br convert --in "./output/drawing.dxf" --out "./output/drawing.dwg" --version 2018

# 4. 运行 .scr 脚本
& $py $br run-scr --in "./output/drawing.dwg" --scr "./output/fix.scr"

# 5. 原生 AutoCAD 2025 打印矢量 PDF（并可经 pymupdf 同步转高清 PNG）
& $py $br plot-pdf --in "./output/drawing.dwg" --out "./output/drawing.pdf" --sheet A3L --layout Model --ctb monochrome.ctb --scale 1=1 --png-out "./output/drawing_pdf.png" --dpi 220

# 6. 渲染高清白底工程预览 PNG（支持 --layout 渲染图纸空间视口）
& $py $br render --in "./output/drawing.dxf" --out "./output/preview.png" --dpi 220
```
