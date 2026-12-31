# AutoCAD Master

[简体中文](README.md) | [English](README.en.md)

**高精度、高确定性的 AutoCAD 2016–2026 / DXF 国标工程制图、Revit 2016–2020 离线编译与外部工具挂载、钢/混凝土深水区结构验算、老旧 Excel/Word/PDF 表格保真与防裁切多模态 QA、以及 Word OMML 计算书联动 Skill / DSH 插件。**

> 本项目基于 **Google Antigravity** 平台，由 **Gemini 4 Neon** 协作完成设计与构建。

核心理念：**「强模型自主定制为主 + 确定性工具箱保底线 + 铁面局部放大多模态 QA 门禁」**。严禁靠截图点鼠标画工程图，严禁手改尺寸文字凑假标注，严禁放弃老旧表格原模板从零重写，严禁没看图静默放行。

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
- **Revit 2016 离线真编译校验与一键外部工具挂载（v3.1.0 新增）**：
  - `scripts/revit2016_bridge.py` 直接调用 Windows 内置 `.NET 4 / C# 5` 官方编译器（`csc.exe`，**无需安装 Visual Studio**）链接本机 `RevitAPI.dll` 与 `RevitAPIUI.dll`；
  - `compile-verify` 在终端即刻暴露 API 误用（如误写 Revit 2021+ 的 `ForgeTypeId` / `Floor.Create`）或 C# 6+ 语法错误，做到 0 编译错误再交付；
  - `install-addin` 一键编译 `.dll` 并注册到 Revit 2016「附加模块 → 外部工具」，告别宏管理器手动复制粘贴（支持 `uninstall-addin` 一键清理）；
  - 随包提供 `examples/revit2016_smoke_cmd.cs` 烟雾测试与 `references/revit-2016-automation.md`（含 `CAD → Revit 2016` 必转 `--version 2013` 等避坑红线）。
- **GB 50010-2010(2015) 钢筋混凝土梁确定性验算（v3.1.0 新增）**：
  - `scripts/gb50010_helper.py` 覆盖单筋矩形截面正截面受弯（含最小配筋率、单排净距与配筋推荐）、斜截面受剪（含截面限值、配箍率与最大箍筋间距校验）及输入合法性保护，杜绝 `kN·m` vs `N·mm` 换算失误。
- **跨机环境自动探测（v3.1.0 新增）**：
  - `scripts/check_env.py` 自动扫描 Python 依赖、AutoCAD 2016–2026（含注册表本地化子键如 `ACAD-1001:804`）、Revit 2016–2025 与 `MML2OMML.XSL`，支持 `--write-config` 写入本地 `env_config.json`（已被 `.gitignore` 忽略）。
- **AutoCAD 无界面真内核（`accoreconsole.exe`）**：
  - 原生 DXF ↔ DWG 双向转换与 `.scr` 批处理（兼容 `AUTOCAD_CORE_CONSOLE` 与 `ACCORE_PATH` 环境变量，移除硬编码 `/l zh-CN`）；
  - 原生 `-PLOT` 调用 `DWG To PDF.pc3` + `.ctb` 输出真 1:1 矢量 PDF，**支持中文版 `毫米` 与英文版 `MM` 纸张名自动回退**，配合 `pymupdf` 同步导出高清预览 PNG。
- **钢屋架与混凝土深水区验算 + 参数化详图硬断言（v4.0.0 新增）**：
  - `scripts/steel_truss_helper.py` 覆盖角钢角焊缝肢背/肢尖分配（`0.70/0.30`、`0.65/0.35`、`0.75/0.25`）与 `2*hf` 起落弧扣除、填板间距校核、支座底板抗弯与柱顶局压，并内置 6 项详图几何硬断言（油墨净距焊缝全包络、屋脊节点板缩进、邻杆 `>=20 mm` 净距、连续杆件外推折断线、焊缝引线零穿非目标杆、立面/断面同源投影）；
  - `scripts/gb50010_helper.py` 扩展至跨中 T 形截面受弯、上部纵筋避让次梁 `h0` 折减、支座折减/塑性调幅、弯起筋与主次梁附加箍筋/吊筋、GB 50010 裂缝宽度 `w_max` 与挠度 `f` 验算、以及全跨 $M_r(x) \ge M_{\text{env}}(x)$ 与标注 `disjoint` 断言；
  - `scripts/cad_layout_helper.py` 新增前景遮挡裁剪/虚线化 `draw_occluded_polygon()`、表格自适应防出格 `fit_text_height()` / `_fit_h()` 与窄净距双行折排 `fit_narrow_gap_label()`。
- **老旧 Excel / Word / PDF 表格模板保真与防裁切多模态 QA（v4.0.0 新增）**：
  - `scripts/excel_template_guard.py` 专治老软件导出的数千合并格静态死表（`formulas=0`）：原地克隆清洗 `'??'` 等损坏字体（防 PDF 回退 `MS-Gothic`）、保留白底与无框表头、合并格感知只增不减行高防“半截字假乱码”、修补合并格断边；
  - `scripts/doc_table_qa.py` 提供 PDF 四维确定性照妖镜（`font_audit` / `clip_audit` / `hygiene_audit` / `structure_audit`）与 `visual_sample` 自动抽样渲染，并与 CAD 裁剪共用 `visual_review_manifest.json` 交付闸门。
- **原生可编辑 Word 公式计算书（OMML，Office/WPS 双通道）**：
  - `docx_math_helper.py` 优先走 Microsoft Office `MML2OMML.XSL`（支持 `MML2OMML_XSL` 与 `env_config.json` 配置），**无 Office / 仅装 WPS 时自动回退纯 Python `mathml2omml`**，直接输出双击可编辑的原生公式与规范化计算书。

---

## 兼容性范围（实测与自动探测）

| 软件 | 适配范围 | 实测情况 | 说明 |
| :--- | :--- | :--- | :--- |
| **AutoCAD** | **`2016–2026`** | **`2018`、`2025` 真机实测通过** | 纯 `.dxf` 建模/DRC/渲染/计算书**无需安装 AutoCAD**；`accoreconsole.exe` 自动扫注册表与磁盘，中英文纸张名（`毫米`/`MM`）自动回退；导给 Revit `2016–2017` 链接的 `.dwg` 请用 `--version 2013` |
| **Revit** | **`2016–2020`** | **`2016` 全链路实测（编译+挂载+建模）；`2020` 真实 `RevitAPI.dll` 离线编译全绿** | 基于 Windows 内置 `.NET 4 / C# 5` `csc.exe` + 旧版 `DisplayUnitType` / `NewFloor` API；`install-addin --year auto` 自动匹配检测到的年份 |
| **Revit `2021+`** | **暂不支持** | — | `2021+` 改用 `ForgeTypeId`/`UnitTypeId`，`2022+` 改用 `Floor.Create`，`2025+` 升级为 `.NET 8`（无法由内置 `.NET 4 csc.exe` 编译）；`check` 会给出明确警告 |
| **Word / WPS** | Office 2015/2016+ / WPS | Office `MML2OMML.XSL` 实测通过 | 优先走 `MML2OMML.XSL`，无 Office 时自动回退纯 Python `mathml2omml` |

---

## v4.0.0 重大升级（CAD 盲区清零 + 结构深水区 + 老旧表格保真 + 统一多模态 QA 门禁）

1. **架构松绑与统一多模态视觉协议（`SKILL.md` + `references/drafting-patterns.md`）**：
   - 从固定 6 步流程升级为「强模型自主定制为主 + 确定性工具箱保底线 + 单图高分辨率盲审门禁」；
   - 确立 **「先试看图，真实报错才降级」** 视觉自适配协议（同时适配 Gemini 与开启多模态视觉的 DeepSeek / DSH 通道；CAD 图纸与老旧 Excel/Word/PDF 表格共用 `visual_review_manifest.json` 交付闸门）；
   - 写入「单图逐轮盲审 + 先记可见事实后判级 + 标 `未核实` → 源码数学交叉验真再改图」与「3 次卡点分级熔断」纪律。
2. **`scripts/cad_bridge.py` 盲区补全与批检/裁剪升级**：
   - `new-gb` 标题栏改为显式计算 `MIDDLE_LEFT` 坐标，解决轻量国产 CAD 看图软件对 `MIDDLE_CENTER` 偏移出格的问题；
   - 新增 `TEXT vs CIRCLE` 碰撞检测（智能放行居中轴号气泡与大圆内部说明，精准拦截标题压轴号圆圈与穿圆周）；
   - `near_miss_gaps` 与 `text_overlaps` 升级 `STRtree` 空间索引并提高上限，显式披露 `skipped_checks` 与 `blind_spot_notices`（特别是 `DIMENSION == 0` 自绘尺寸盲区）；
   - 新增非阻断 `engineering_lint`（扫描 `Mr_neg`/`w_max`/`Beam`/`旧稿`/`略`/Unicode 负号 U+2212 等编程腔与草稿词）；
   - 新增 `inspect --summary`、`batch-inspect --log-dir`、`render --crop`、`crop`（矢量 DXF/DWG + 光栅 PNG）与 `verify-review` 闸门校验子命令。
3. **绘图引擎与钢/混结构深化扩展**：
   - `scripts/cad_layout_helper.py` 新增前景遮挡裁剪/虚线化 `draw_occluded_polygon()` / `draw_occluded_segment()`、表格自适应字高 `fit_text_height()` / `_fit_h()` 与窄净距双行折排 `fit_narrow_gap_label()`；
   - 新增 `scripts/steel_truss_helper.py`（角焊缝分配与 `2*hf` 起落弧、填板间距、支座底板与局压验算 + 6 项节点详图几何硬断言与立面/断面同源投影）；
   - 扩展 `scripts/gb50010_helper.py`（T 形截面、避让次梁 `h0` 折减、支座折减/调幅、弯起筋与附加箍筋/吊筋、裂缝/挠度、`Mr(x) >= M_env(x)` 与包络标注 `disjoint` 断言）。
4. **老旧 Excel / Word / PDF 表格保真与防裁切 QA**：
   - 新增 `scripts/excel_template_guard.py`（`inspect` / `sanitize` / `autofit-rows` / `ensure-merged-borders`）；
   - 新增 `scripts/doc_table_qa.py`（`font_audit` / `clip_audit` / `hygiene_audit` / `structure_audit` / `visual_sample`）。

## v3.1.2 适配范围扩展与探测修复

- **明确并实测扩展兼容范围**：AutoCAD **`2016–2026`**（`2018`/`2025` 实测），Revit **`2016–2020`**（`2016` 全链路实测 + **`2020` 真实 `RevitAPI.dll` 离线烟雾与全 API 切面编译 0 错误通过**；`2021+` 暂不适配并给出明确提示）。
- **`revit2016_bridge.py` 升级**：`--year` 支持 `auto` 自动从检测到的 Revit 目录提取目标年份（默认回退 `2016`）、多版本并存时优先 `2016–2020`、新增 `X:\revit\Revit YYYY\` 磁盘扫描路径、默认值改为 ASCII 按钮名 `CourseDesignAI Build`，并在检测到 Revit `2021+` 时输出明确不兼容警告。
- **`check_env.py` 升级**：同步补齐 `X:\revit\Revit YYYY\Revit.exe` 自动探测路径。

## v3.1.1 实战修复补丁

基于真实 DeepSeek / DSH + AutoCAD 2018 + Revit 2016 + 混凝土课设全链路实测反馈修复：
1. **修复 `docx_math_helper.py` 插图被裁切问题**：新增 `add_figure(doc, image_path, width_cm=14.0, caption=None)`（显式设置 `line_spacing = 1.0`），避免受 `Normal` 样式固定 `22 pt` 行距影响导致 Word 中图片只剩顶部细条。
2. **修复 `revit2016_bridge.py` `.addin` 中文按钮名乱码风险**：manifest 改为 `utf-8-sig`（UTF-8 BOM）写出，并在检测到非 ASCII `--name` 时返回友好提示（仍推荐简洁 ASCII 按钮名以获最佳兼容性）。
3. **补充 `references/revit-2016-automation.md` 第四章（6 条真实项目踩坑）**：`RoomTagType` 必须经 `FamilySymbol`/`OST_RoomTags` 转换、`IFailuresPreprocessor` 须用 `IList<FailureMessageAccessor>` + `DeleteWarning`、视图比例用 `plan.Scale = 50`、窗台高度枚举为 `INSTANCE_SILL_HEIGHT_PARAM`、事务与 `ExportImage` 前缀重命名规则及 `.addin` 编码说明。
4. **完善 `SKILL.md` 实操护栏**：写明 `steel_section_helper.make_double_angle(single, gusset_gap_mm=10.0, arrangement="auto")` 准确签名、优先复用内置验算/避线助手、`add_figure()` 防裁图以及 `SimSun` 负号 `-` / 下标 `l₀₁` 字体避坑。

## v3.1.0 更新日志（新增功能与 Bug 修复）

### 新增功能
1. 整合 **Revit 2016 离线编译与外部工具挂载补丁**（`scripts/revit2016_bridge.py`、`examples/revit2016_smoke_cmd.cs`、`references/revit-2016-automation.md`）。
2. 新增 **`scripts/gb50010_helper.py`**：GB 50010-2010(2015) 钢筋混凝土矩形梁受弯/受剪验算与配筋推荐引擎。
3. 新增 **`scripts/check_env.py`**：自动扫描本机 Python 依赖、AutoCAD（2016–2026 注册表/磁盘）、Revit（2016–2025）与 `MML2OMML.XSL`。
4. 升级 **`scripts/cad_bridge.py`**：
   - 新增 Windows 注册表（含多语言本地化子键）自动发现；
   - 新增 `LWPOLYLINE` / `CIRCLE` / `ARC` 纳入 `STRtree` 文字压线审计（自动跳过图框/剖面线/视口层）；
   - 新增 `--ascii-map` 60×20 字符布局视窗，方便纯文本模型快速感知图面密度与碰撞分布；
   - 新增中英文 PDF 纸张名（`毫米` / `MM`）自动回退，并移除硬编码 `/l zh-CN`。
5. 升级 **`scripts/docx_math_helper.py`**：新增纯 Python `mathml2omml` 无 Office / WPS 回退通道及 `MML2OMML_XSL` / `env_config.json` 配置读取。
6. 扩充 **`references/gb-structural-standards.md`**（覆盖建筑/道路/市政制图标准与比例规范）并新增 **`references/opensource-ecosystem.md`**（开源依赖与装配参考）。

### Bug 修复与兼容性完善
1. **修复 `revit2016_bridge.py` XML 注入/损坏风险**：生成 `.addin` manifest 时对 `Name`、`Assembly`、`FullClassName`、`year` 增加 XML 转义（`xml.sax.saxutils.escape`），避免用户名或插件名含 `&`、`<`、`>` 等字符导致 Revit 加载失败。
2. **修复 `revit2016_bridge.py` 类名探测误判**：`detect_command_class()` 扫描前自动剔除 C# `//`、`/* */` 注释与字符串字面量，防止误抓注释掉的类名或命名空间。
3. **修复 `revit2016_bridge.py` 边界检查**：过滤空的 `extra_refs`、补齐 `smoke-test` 缺失文件友好报错，并在检测到的 Revit 安装年份与 `--year` 不一致时给出提示。
4. **修复 `references/revit-2016-automation.md` C# 5 语法错误**：将文档中不兼容内置 `csc.exe` 的 C# 6 写法（`=>` 表达式方法体）修正为标准 C# 5 块语句 `{ return ...; }`，并补齐 `revit2016_bridge.py` 零 VS 主推流程。
5. **完善 `gb50010_helper.py` 输入校验**：对非法混凝土/钢筋牌号、负弯矩/剪力、零/负截面尺寸与箍筋间距返回结构化 `{"ok": false, "error": ...}`，并修复 `As_req == 0` 除零边界。
6. **完善环境变量与旧版示例兼容性**：
   - `cad_bridge.py` 与 `check_env.py` 同时兼容 `AUTOCAD_CORE_CONSOLE` 与 `ACCORE_PATH`，并保留 `CAD_TMP_DIR` 覆盖能力；
   - `docx_math_helper.py` 保留 `init_usc_doc` / `add_usc_heading` 别名，确保既有 `examples/truss-showcase/` 示例零改动正常运行；
   - DSH Bundle (`package.json` + `lib/index.js`) 同步打包 `examples/revit2016_smoke_cmd.cs`，确保插件安装后立即可跑 `revit2016_bridge.py smoke-test`。

---

## 目录结构

```text
autocad-master/
├── SKILL.md                          # AI Agent Skill 入口指引
├── package.json                      # DSH Skill Bundle 清单（零 npm 依赖）
├── cordis.patch.yml                  # DSH / Cordis 插件挂载补丁
├── screenshots.json                  # DSH 插件商店预览图配置
├── lib/
│   └── index.js                      # 自动同步至 ~/.dsh/skills/autocad-master/（保护手动目录）
├── data/
│   └── gb50017_buckling.json         # GB 50017-2017 附录 D 三源核实稳定系数数据
├── references/
│   ├── gb-standards.md               # 国标机械制图速查
│   ├── gb-structural-standards.md    # 国标建筑/结构/市政制图与 DRC 契约
│   ├── drafting-patterns.md          # 双比例钢屋架、对齐弯矩包络、老旧 DWG 与表格保真实战范式
│   ├── gb50017-checker.md            # GB 50017 验算溯源、EN 10056 vs GB/T 706 对比说明
│   ├── revit-2016-automation.md      # Revit 2016–2020 API 红线、C# 5 规范与 CAD 联动避坑
│   └── opensource-ecosystem.md       # 开源依赖全景清单与装机指南
├── scripts/
│   ├── check_env.py                  # 一键探测 Python / AutoCAD / Revit / MML2OMML.XSL
│   ├── cad_bridge.py                 # 建国标底图 / STRtree DRC(含圆碰撞+lint) / batch-inspect / crop / verify-review / -PLOT / 渲染
│   ├── cad_layout_helper.py          # STRtree 标签避线 + 前景遮挡虚实裁剪 + 表格防出格 + 窄净距折排
│   ├── steel_truss_helper.py         # 钢屋架角焊缝/填板/支座验算 + 6 项节点详图几何硬断言与同源投影
│   ├── gb50017_helper.py             # 附录 D 查表/公式双核与设计说明审计
│   ├── gb50010_helper.py             # GB 50010 矩形/T 形梁受弯/受剪/吊筋/裂缝/挠度/包络断言
│   ├── steel_section_helper.py       # GB/T 706-2016 角钢/双角钢精确计算
│   ├── excel_template_guard.py       # 老旧 .xlsx 模板诊断、克隆清洗、只增不减防裁切行高与合并格补边
│   ├── doc_table_qa.py               # PDF 表格四维照妖镜（字体/半截字裁切/卫生/重复表号）+ 自动抽样渲染
│   ├── revit2016_bridge.py           # Revit 2016–2020 离线 csc.exe 编译验证与 .addin 一键挂载
│   ├── docx_math_helper.py           # LaTeX -> 原生 Word OMML 公式（Office/WPS 双通道）+ add_figure 防裁图
│   └── section_properties/           # 闭式圆弧/直线截面属性积分核心（MIT）
├── examples/
│   ├── revit2016_smoke_cmd.cs        # Revit 2016 纯 C# 5 烟雾编译与轴网命令模板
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

# 完整安装（2D CAD + 表格/PDF QA + 结构有限元 + Word OMML 计算书）
pip install -r requirements.txt

# 或极速最小安装（仅跑 2D DXF 制图、DRC、高清裁剪与老旧 Excel/PDF 表格 QA）
pip install ezdxf shapely matplotlib pillow fonttools pymupdf openpyxl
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

# 5. 纯 Python 高清预览渲染与局部高倍裁剪 + 视觉核验门禁（无需 AutoCAD）
python .\scripts\cad_bridge.py render --in ".\output\base.dxf" --out ".\output\preview.png" --dpi 220
python .\scripts\cad_bridge.py crop --in ".\output\base.dxf" --out-dir ".\output\crops" --box "title:260,0,420,50"
python .\scripts\cad_bridge.py verify-review ".\output\crops\visual_review_manifest.json"

# 6. 老旧 Excel 表格保真防裁切与 PDF 表格照妖镜
python .\scripts\excel_template_guard.py inspect ".\tpl\old_table.xlsx"
python .\scripts\excel_template_guard.py sanitize --in ".\tpl\old_table.xlsx" --out ".\output\work.xlsx"
python .\scripts\excel_template_guard.py autofit-rows --in ".\output\work.xlsx" --out ".\output\work_fit.xlsx"
python .\scripts\excel_template_guard.py ensure-merged-borders --in ".\output\work_fit.xlsx" --out ".\output\final.xlsx"
python .\scripts\doc_table_qa.py audit ".\output\final.pdf" --sample-dir ".\output\pdf_samples"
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

## 作为 AI Agent Skill / DSH 插件使用（兼容 DeepSeek / DSH）

本仓库同时是一个 **零依赖 DeepSeek Harness (DSH) Skill Bundle 插件**（含 `package.json` + `cordis.patch.yml` + 自动同步脚本），启动时会自动将 `autocad-master` 同步至 `~/.dsh/skills/autocad-master/`（若目标目录为手动放置且无插件托管标记，则自动跳过、不会覆盖你的本地修改）。

### 方式一：DSH 一键插件安装（推荐）

```bash
# 从 GitHub Release 安装预打包 tarball（推荐，最快）
dsh plugin add https://github.com/wushenjiaotu-ui/autocad-master/releases/download/v4.0.0/dsh-autocad-master-4.0.0.tgz

# 或直接从 GitHub 仓库安装
dsh plugin add github:wushenjiaotu-ui/autocad-master

# 指定桌面端 profile 安装时可加 --profile desktop：
# dsh plugin --profile desktop add https://github.com/wushenjiaotu-ui/autocad-master/releases/download/v4.0.0/dsh-autocad-master-4.0.0.tgz
```

### 方式二：手动作为 Skill 目录安装

- **DeepSeek Harness (DSH)**：将本仓库放入 `~/.dsh/skills/autocad-master/`（自动识别 `SKILL.md`，重启或刷新技能中心即可调用）。
- **其他 Agent**：兼容 Google Antigravity、Claude Code、Codex 等支持 `SKILL.md` 的工具，放入对应的 `skills/autocad-master/` 目录即可触发。

---

## 致谢与开源项目引用（Respecting Open Source）

本工具链站在众多优秀开源项目的肩膀上构建，特此完整列明引用来源与许可证：

### 1. 直接引用源码或核实数据的开源项目

| 项目 | 许可证 | 引用内容 |
| :--- | :--- | :--- |
| [`ulmewix/Steel_Section_Database`](https://github.com/ulmewix/Steel_Section_Database) | MIT | `scripts/section_properties/` 复用了其纯 Python 闭式圆弧/直线截面属性积分核心，已完整保留原始许可证文件 [`LICENSE.Steel_Section_Database`](scripts/section_properties/LICENSE.Steel_Section_Database)。 |
| [`yuluo554/steel-design-checker`](https://github.com/yuluo554/steel-design-checker) | MIT | `data/gb50017_buckling.json` 提取了其三源核实的 GB 50017-2017 附录 D 轴心受压稳定系数表（953 格）与表 D.0.5 拟合公式系数，并参考了其设计说明核查规则思路（详见 [`references/gb50017-checker.md`](references/gb50017-checker.md)）。 |

### 2. 运行依赖的核心开源库

| 项目 | 许可证 | 在本工具链中的作用 |
| :--- | :--- | :--- |
| [`mozman/ezdxf`](https://github.com/mozman/ezdxf) | MIT | DXF 建模、图层、标注与实体审计核心引擎 |
| [`shapely/shapely`](https://github.com/shapely/shapely) | BSD-3-Clause | 节点板包容净距碰撞校验与 `STRtree` 空间避线/压线检测 |
| [`anastruct/anaStruct`](https://github.com/anastruct/anaStruct) | LGPL-3.0-or-later | 2D 结构有限元内力与线性叠加交叉校验 |
| [`robbievanleeuwen/concrete-properties`](https://github.com/robbievanleeuwen/concrete-properties) | MIT | （可选）钢筋混凝土截面极限弯矩与开裂刚度复核 |
| [`pymupdf/PyMuPDF`](https://github.com/pymupdf/PyMuPDF) | AGPL-3.0 / 商业 | AutoCAD 打印矢量 PDF 转高清 PNG、以及 PDF 表格四维照妖镜（字体/半截字/卫生/结构审计） |
| [`openpyxl`](https://foss.heptapod.net/openpyxl/openpyxl) | MIT | 老旧 `.xlsx` 模板无损克隆清洗、合并格感知行高自适应与断边修补 |
| [`python-openxml/python-docx`](https://github.com/python-openxml/python-docx) | MIT | 工程计算书 Word 文档生成与表格/插图排版 |
| [`roniemartinez/latex2mathml`](https://github.com/roniemartinez/latex2mathml) | MIT | LaTeX 公式转 MathML，配合 Office `MML2OMML.XSL` 生成可编辑原生 Word OMML 公式 |
| `mathml2omml`（可选） | MIT | 无 Microsoft Office（如 WPS）环境下的纯 Python MathML → OMML 回退转换 |
| `numpy` / `scipy` / `matplotlib` / `pillow` / `fonttools` / `lxml` | BSD / MIT 等 | 数值计算、渲染绘图、CJK 字体元数据解析与 XML 处理 |

- **重要免责声明**：本工具包用于工程学习、课程设计与辅助制图校验。上游型钢数据与规范条文涉及多版本差异，正式施工图与签审计算书**必须**由注册工程师对照现行有效国家标准全文及官方型钢表人工复核。

## License

[MIT](LICENSE)

---

## English Overview

> Full English documentation: [README.en.md](README.en.md)

**AutoCAD Master** is a deterministic AutoCAD 2016–2026 / DXF engineering drafting, Revit 2016–2020 offline C# 5 compile-verify & addin deployment, GB 50017 steel truss / GB 50010 RC deep verification, legacy Excel/Word/PDF table fidelity & anti-clipping multimodal QA, and Office/WPS-compatible native Word OMML calculation-book toolkit & DSH Skill Bundle.

> Built in **Google Antigravity** with **Gemini 4 Neon**.

- **v4.0.0 Highlights**: Unbundled toolbox + unified multimodal visual QA gate (`visual_review_manifest.json` shared across CAD crops and PDF table samples); upgraded `cad_bridge.py` (`MIDDLE_LEFT` title blocks, `TEXT vs CIRCLE` bubble collision, spatial-indexed higher limits + explicit `skipped_checks`/`blind_spot_notices`, non-blocking `engineering_lint`, `batch-inspect`, `crop`, `verify-review`); added foreground occlusion clipping (`draw_occluded_polygon`) & `_fit_h()` table fitting in `cad_layout_helper.py`; added `steel_truss_helper.py` (fillet weld toe/heel split, stitch plates, support bearing, 6 detail geometry hard assertions & coupled elevation/section views); extended `gb50010_helper.py` (T-beams, crossing `h0` drop, bent-up bars/hangers, crack width/deflection, `Mr(x)>=M_env(x)` & label disjoint assertions); added `excel_template_guard.py` & `doc_table_qa.py` for legacy spreadsheet fidelity & anti-clipping PDF audits; added `references/drafting-patterns.md`.

Quick start: `pip install -r requirements.txt`, then run `python examples/truss-showcase/calc_truss_spec_v3.py`, `draw_truss_a3_v3.py`, and `build_calc_excerpt_v3.py`.

Third-party attributions: `scripts/section_properties/` ([`ulmewix/Steel_Section_Database`](https://github.com/ulmewix/Steel_Section_Database), MIT) and `data/gb50017_buckling.json` ([`yuluo554/steel-design-checker`](https://github.com/yuluo554/steel-design-checker), MIT), plus open-source dependencies `ezdxf` (MIT), `shapely` (BSD-3-Clause), `anaStruct` (LGPL-3.0+), `concreteproperties` (MIT, optional), `PyMuPDF` (AGPL-3.0/Commercial), `python-docx` (MIT), and `latex2mathml` (MIT). Designed for **DeepSeek / DeepSeek Harness (DSH)** and other `SKILL.md`-compatible AI agents. Always verify final deliverables against official national standards and qualified engineering review.

