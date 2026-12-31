---
name: autocad-master
description: 高精度、高确定性的 AutoCAD 2016–2026/DXF 国标工程制图、Revit 2016–2020 离线编译与挂载、钢/混凝土深水区结构验算、老旧 Excel/Word/PDF 表格保真与防裁切多模态 QA 及 Word OMML 计算书联动技能。采用「强模型自主定制为主 + 确定性工具箱保底线 + 局部放大多模态目检门禁」架构。凡涉及 2D 工程图、机械零件图、钢结构/混凝土施工图、Revit 2016–2020 建模脚本、老旧工程/造价表格整理导出 PDF，或检查修复 .dwg/.dxf/.xlsx/.pdf 图表时使用。
---

# AutoCAD Master v4（高精度确定性 CAD 与工程图表工程师）

核心定位：**「强模型自主定制为主 + 确定性工具箱保底线 + 铁面局部放大多模态 QA 门禁」**。  
严禁靠截图点鼠标画图，严禁手改尺寸文字凑假标注，严禁放弃老旧表格原模板从零重写，严禁没看图就静默放行。

---

## 一、环境基准与依赖分层
- **核心最小依赖（2D 制图 + DRC + 老旧表格/PDF QA 即可跑通）**：Python 3.11+ 配 `ezdxf`、`shapely`、`matplotlib`、`pillow`、`pymupdf`、`openpyxl`、`fonttools`。
- **结构验算与计算书扩展依赖（按需安装）**：`anastruct`、`scipy`、`numpy`、`python-docx`、`latex2mathml`、`lxml`（可选 `concreteproperties`、`sectionproperties`）。
- **AutoCAD 2016–2026 无界面真内核**（`2018`/`2025` 实测）：`accoreconsole.exe`（自动探测注册表、`PATH`、`env_config.json`、`AUTOCAD_CORE_CONSOLE`/`ACCORE_PATH` 或 `--accore`；中英双语纸张名自动回退）。
- **Revit 2016–2020 离线真编译与挂载**（`2016` 全链路实测、`2020` 离线编译验证通过；`2021+` 暂不适配）：Windows 内置 `.NET 4 / C# 5` `csc.exe` + 本机 `RevitAPI.dll`/`RevitAPIUI.dll`。
- **Office / WPS 原生公式**：优先调用本机 `MML2OMML.XSL`，缺失时自动回退纯 Python `mathml2omml`。

## 二、工具箱清单（按需组合，不写死僵化流程）

### CAD 制图、渲染与 DRC 门禁
- `scripts/check_env.py`：一键探测 Python 依赖、AutoCAD 2016–2026、Revit 2016–2025 与 `MML2OMML.XSL`（`--write-config`）。
- `scripts/cad_bridge.py`：
  - `new-gb`：国标机械/结构底图（`simsun.ttc` 扩展字体元数据 + 跨看图器兼容 `MIDDLE_LEFT` 标题栏坐标）。
  - `inspect` / `batch-inspect`：全面 DRC 审计（`STRtree` 空间索引提限 + `TEXT vs CIRCLE` 轴号气泡碰撞 + `skipped_checks`/`blind_spot_notices` 盲区显式披露 + 非阻断 `engineering_lint` 去编程腔 + `--summary` 紧凑输出）。
  - `crop` & `verify-review`：支持 DXF/DWG 矢量高倍裁剪与 PNG 像素/归一化裁剪，自动注册 `visual_review_manifest.json` 交付闸门。
  - `convert` / `plot-pdf` / `run-scr` / `render`（支持 `--crop x0,y0,x1,y1` 矢量局部高清渲染）。
- `scripts/cad_layout_helper.py`：`CollisionAvoidPlacer` 避线/避字布局器 + `draw_occluded_polygon()` / `draw_occluded_segment()` 前景遮挡裁剪/虚线化 + `fit_text_height()` / `_fit_h()` 表格防出格 + `fit_narrow_gap_label()` 窄净距双行折排。

### 结构深化验算与参数化几何断言
- `scripts/steel_section_helper.py` + `scripts/section_properties/`：国标 GB/T 706-2016 常用角钢/双角钢闭式截面精确计算。
- `scripts/gb50017_helper.py` + `data/gb50017_buckling.json`：GB 50017-2017 附录 D 稳定系数 953 格三源核实表 + 表 D.0.5 公式交叉校验 + 钢结构设计说明核查。
- `scripts/steel_truss_helper.py`：角钢角焊缝肢背/肢尖分配（`0.70/0.30`、`0.65/0.35`、`0.75/0.25`）与 `2*hf` 起落弧扣除、压/拉杆填板间距校核、支座底板抗弯与柱顶局压验算，以及 **6 项详图硬断言**（油墨净距焊缝全包络、屋脊节点板缩进防穿盖板、邻杆净距 `>=20 mm`、连续杆件外推折断线、焊缝引线零穿非目标杆件、立面/断面同源投影）。
- `scripts/gb50010_helper.py`：矩形/T 形截面受弯、上部纵筋避让次梁 `h0` 折减、塑性调幅/支座边缘弯矩折减、斜截面抗剪（含弯起筋与主次梁附加箍筋/吊筋）、裂缝宽度 `w_max` 与挠度 `f` 验算、全跨 $M_r(x) \ge M_{\text{env}}(x)$ 及弯矩包络标注 `disjoint` 断言。

### 老旧表格保真、PDF 质检与 Word/Revit 联动
- `scripts/excel_template_guard.py`：老旧 `.xlsx` 模板 `inspect`（含 `formulas=0` 静态表/异常字体/合并格/OOXML drawings 预警）、`sanitize`（克隆副本清洗 `'??'` 等损坏字体）、`autofit-rows`（合并格感知、东亚 2×/ASCII 1× 宽计算、只增不减防半截字）、`ensure-merged-borders`（补全合并格断边，不给无框表头乱加框）。
- `scripts/doc_table_qa.py`：PDF 表格/计算书确定性照妖镜（`font_audit`、`clip_audit`、`hygiene_audit`、`structure_audit`、`visual_sample` 并自动接入 `visual_review_manifest.json`）。
- `scripts/docx_math_helper.py`：LaTeX → 原生 Word OMML 公式 + `add_figure()` 单倍行距防裁图。
- `scripts/revit2016_bridge.py`：Revit 2016–2020 离线 C# 5 真编译校验与外部工具挂载。

### 参考规范手册
- 机械制图：`references/gb-standards.md`
- 建筑/结构多比例制图契约：`references/gb-structural-standards.md`
- **双比例钢屋架 / 对齐弯矩包络 / 老旧 DWG 与表格保真实战范式**：`references/drafting-patterns.md`
- GB 50017 验算溯源与 `concreteproperties`：`references/gb50017-checker.md`
- Revit 2016–2020 API 红线：`references/revit-2016-automation.md`
- 开源依赖生态：`references/opensource-ecosystem.md`

---

## 三、视觉能力自适配与单图高分辨率盲审铁律（CAD + Excel/Word/PDF 通用）

1. **先试看图，真实报错才降级**
   - 严禁任何模型（包括挂载支持视觉的 `deepseek-flash` / DSH 多模态通道）预设自己不能看图；严禁用 `--ascii-map` 或 OCR 替代目检（`--ascii-map` 仅为布局坐标辅助）。
   - 生成 `crop_*.png` 或表格渲染页 PNG 后，必须先实际调用看图工具（`read_file`）。
   - **仅当真实调用返回“不支持图像 / 拦截二进制”报错时**，才允许在 `visual_review_manifest.json` 中标为 `UNVERIFIED_NO_VISION` 并原样填入报错文本，对外明确输出 `[纯代码 DRC 已过 · 视觉未核验]` 及待核验图片清单，交由具视觉能力的模型或人工复查。
2. **单图逐轮高清盲审 + 先记可见事实后判级**
   - 严禁同轮一次性塞入 5~7 张高倍图走过场；每次高分辨率只看 **1 张** 局部裁剪图或表格页 PNG。
   - 审图必须先客观写出可见几何/版式事实（构件净距、折断线、虚实遮挡、引线落点、表框与行高裁切、右边界备注），再定 P0/P1/P2；凭像素无法确证项必须标 **`未核实`**，严禁脑补。
   - 批量连续审多张图时，建议按学科/模块分批（如审完 5~6 张落盘结论后执行一次 `/compact` 再续审）。
3. **视觉初筛后必做“源码数学交叉验真”再动笔**
   - 发现疑似问题或 `未核实` 项后，必须先回查源码坐标与力学公式逐条验真（既能把隐蔽穿模升格为确凿 P0，也能筛除假警报避免越改越乱）。
4. **共用 `visual_review_manifest.json` 交付闸门**
   - `cad_bridge.py crop` 与 `doc_table_qa.py visual-sample` 会自动初始化/重置条目为 `UNVERIFIED`。
   - 封版交付前必须运行 `cad_bridge.py verify-review <manifest.json>`，拦截仍为 `UNVERIFIED`、事实不足 15 字或空话敷衍的“假通过”。
5. **裁剪覆盖清单**
   - CAD 局部裁剪必覆盖：**核心密集节点 + 视图标题/轴号圆圈区 + 表格最右侧备注列（直至图框右缘）**。

---

## 四、老旧 Excel / Word / PDF 表格模板保真与去 AI 味铁律

1. **改前先“看原貌”**：动老旧 `.xlsx` / `.docx` 模板前，先将其导出 PDF/PNG（或由 `visual_sample` 采样）让多模态模型（含开启视觉的 DeepSeek 通道）**亲眼看一遍原貌**（纯白底细黑线、无框表头、扉页下划线、合并格排版），禁止光读代码脑补样式。
2. **严禁重写新表与配色污染**：
   - 有模板必须先跑 `excel_template_guard.py inspect` 核对合并格与 `formulas=0` 静态导出特征；
   - 必须通过 `sanitize` 克隆副本原地修改（绝不改动原件、绝不从零重建表），清洗 `'??'` 等损坏字体为 `宋体`/`Times New Roman` 防回退 `MS-Gothic`；
   - 严禁擅自刷灰蓝表头、淡黄合计行，严禁给原本无框的工程名称/标段/页码表头乱套粗黑方框。
3. **防半截字与防断线**：填值后必跑 `autofit-rows`（只增不减，绝不小于原模板行高）与 `ensure-merged-borders`（仅补齐有框合并格的断边）。
4. **PDF 成品照妖镜 + 看着图改代码**：导出 PDF 后运行 `doc_table_qa.py audit <out.pdf> --sample-dir <dir>`，清除 `旧稿`/`案例模板`/`按旧稿计`/`暂填`/`待补`/`略`/`若干`/`TODO`/`Draft`、裸 ASCII `m2`/`m3` 与 `≈`、复读机备注列（>60% 重复）及误导变体表（重复表号），再按单图盲审门禁核验渲染 PNG。

---

## 五、工程红线、分级熔断与防呆纪律

- **同源真源**：力学求解与几何参数统一冻结进 `spec.json`，驱动图纸 + 材料/钢筋表 + Word 计算书三端同步；`inspect` 阻断门必须清零，并显式核查 `text_circle_collisions`、`skipped_checks`、`blind_spot_notices`（特别是自绘尺寸导致 `DIMENSION == 0` 时的盲区提示）。
- **纯正中文工程语言（`GB/T 50105-2010`）**：禁单线火柴棍与浮盒假大样；禁代码变量名与英文工程腔（`Mr_neg`/`Mr_pos`/`M_env`/`w_max`/`Beam`/`Node`/`Span`/`Draft`/`TODO`/`Unit: mm`）；`matplotlib` 用 `SimSun` 时严禁用 Unicode 负号 `−`（U+2212），一律用 ASCII `-`。
- **分级熔断（3 次即停，禁凑笨补丁）**：
  1. 同一断言/碰撞修改 2 次仍未优雅通过，或同一报错连续卡住 3 次 → **立即暂停并摊出根因**，严禁靠硬编码像素偏移凑补丁；
  2. 涉及跨构件/全局参数变更或规范口径歧义 → 上报统筹重定根解。
- **Windows 防呆与批检省流**：用户目录含单引号时一律写独立 `.py` 脚本执行（勿用 PowerShell `-c` 内联单引号）；多张图纸批检用 `cad_bridge.py batch-inspect --log-dir` 输出精简摘要，避免长日志撑爆上下文。

---

## 六、CLI 速查

```powershell
$py = "python"
$br = ".\scripts\cad_bridge.py"

# 1. 创建国标底图（MIDDLE_LEFT 标题栏 + SimSun 扩展字体元数据）
& $py $br new-gb --sheet A3L --std struct --scale 1 --title "钢屋架施工图" --dwg-no "S-01" --out "./out/base.dxf"

# 2. 单图 / 批量精简 DRC 审计（含 TEXT vs CIRCLE、skipped_checks、engineering_lint）
& $py $br inspect "./out/drawing.dxf" --summary
& $py $br batch-inspect "./out/*.dxf" --log-dir "./out/logs"

# 3. 高倍局部裁剪并自动注册 visual_review_manifest.json 闸门
& $py $br crop --in "./out/drawing.dxf" --out-dir "./out/crops" --box "ridge:10,120,160,260" --box "title_right:240,5,415,90"
& $py $br verify-review "./out/crops/visual_review_manifest.json"

# 4. AutoCAD 原生转换 / 打印矢量 PDF / 渲染整图或矢量局部
& $py $br convert --in "./out/drawing.dxf" --out "./out/drawing.dwg" --version 2018
& $py $br plot-pdf --in "./out/drawing.dwg" --out "./out/drawing.pdf" --sheet A3L --layout Model --png-out "./out/pdf.png" --dpi 220
& $py $br render --in "./out/drawing.dxf" --out "./out/preview.png" --dpi 220

# 5. 老旧 Excel 模板保真与防裁切（克隆副本清洗 -> 填值后只增不减行高 -> 补断边）
& $py .\scripts\excel_template_guard.py inspect "./tpl/old_table.xlsx"
& $py .\scripts\excel_template_guard.py sanitize --in "./tpl/old_table.xlsx" --out "./out/work.xlsx"
& $py .\scripts\excel_template_guard.py autofit-rows --in "./out/work.xlsx" --out "./out/work_fit.xlsx"
& $py .\scripts\excel_template_guard.py ensure-merged-borders --in "./out/work_fit.xlsx" --out "./out/final.xlsx"

# 6. PDF 表格成品照妖镜 + 自动渲染抽样页并接入 visual_review_manifest.json
& $py .\scripts\doc_table_qa.py audit "./out/final.pdf" --sample-dir "./out/pdf_samples"

# 7. 结构助手自检与 Revit 2016–2020 离线编译挂载
& $py .\scripts\steel_truss_helper.py
& $py .\scripts\gb50010_helper.py
& $py .\scripts\revit2016_bridge.py check
```
