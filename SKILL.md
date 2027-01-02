---
name: autocad-master
description: 高精度、高确定性的 AutoCAD（2018/2025 实测）/DXF 国标工程制图、Revit 2016–2020（2016 全链路实测 / 2020 离线编译通过）离线编译与挂载、GB 50017-2017 钢结构与 GB 50010-2010(2015) 混凝土结构验算、老旧 Excel/Word/PDF 表格保真与防裁切多模态 QA 及 Word OMML 计算书联动技能。采用「强模型自主定制为主 + 确定性工具箱保底线 + 单图高清盲审门禁」架构。凡涉及 2D 工程图、机械/钢结构/混凝土施工图、Revit 2016–2020 建模脚本、老旧工程表格整理导出 PDF、Word 计算书 OMML 审计，或检查修复 .dwg/.dxf/.xlsx/.docx/.pdf 时使用。
---

# AutoCAD Master v4.1（高精度确定性 CAD 与工程图表工程师）

核心定位：**「强模型自主定制为主 + 确定性工具箱保底线 + 铁面单图高清盲审门禁」**。  
严禁靠截图点鼠标画图，严禁手改尺寸文字凑假标注，严禁放弃老旧表格原模板从零重写，严禁没看图或用脚本批量刷绿放行。

---

## 一、按场景必调助手强路由（长会话压缩后严禁绕过）

| 任务场景 | 必调确定性工具（严禁裸写替代） | 对应规范 / 详细契约 |
| :--- | :--- | :--- |
| **出图前图幅与拆页预算** | `cad_bridge.py sheet-budget <json> --strict` / `cad_layout_helper.check_sheet_capacity()` | 2D 装箱 `can_pack_2d`、标准比例/图幅反算 |
| **钢屋架 / 钢构件验算与节点详图** | `steel_section_helper.py` + `gb50017_helper.py` + `steel_truss_helper.py` | `GB 50017-2017`（板厚强度、`[λ]`、16 项构造硬断言） |
| **混凝土梁配筋与弯起筋展开** | `gb50010_helper.py`（`compute_bent_bar_segments` + `assert_elevation_detail_bar_sync`） | `GB 50010-2010(2015)`（全跨包络 + 逐段坐标同源） |
| **制图避碰 / 遮挡裁剪 / 多图合图** | `cad_layout_helper.py`（`CollisionAvoidPlacer`、`draw_occluded_polygon`、`ensure_dimension_geometry`、`merge_dxf_panels`） | 防止合图丢失 `*D*` 标注块与表格文字出格 |
| **无侵入 DXF/DWG 体检与转换** | `cad_bridge.py inspect --scale <d> --summary` / `batch-inspect` / `convert` / `plot-pdf` | 见 `references/qa-gates.md`（递归块、TTF 1.40 字宽、锁检） |
| **需求核销与视觉复核门禁** | `cad_bridge.py crop` + `verify-checklist` + `verify-review --strict-blind --checklist` | `checklist_guard.py` + SHA256 溯源 + 防刷绿 |
| **老旧 Excel 保真与 Word/PDF 双审** | `excel_template_guard.py` + `docx_math_helper.py` + `doc_table_qa.py audit` / `audit-docx` | 原生 OMML、空白页、非白底表头、路径/过程词拦截 |
| **Revit 离线编译挂载 / 环境探测** | `revit2016_bridge.py` / `check_env.py` | `Revit 2016` 全链路实测、`2020` 离线编译通过（`2021+` 不支持） |

- **依赖与兼容**：最小核心依赖 `ezdxf`、`shapely`、`matplotlib`、`pillow`、`pymupdf`、`openpyxl`、`fonttools`（`requirements.txt` 含主版本上限，`requirements-tested.txt` 为实测锁版）；AutoCAD `accoreconsole.exe` 经 `2018`/`2025` 真机实测（中英纸张名自动回退）；Office 缺失时 OMML 自动回退纯 Python `mathml2omml`。
- **参考手册**：[qa-gates.md](references/qa-gates.md)（v4.1 全部 JSON Schema、`all_clean`/`audit_grade`、16 项钢屋架与弯起筋断言、OMML 审计口径）· [drafting-patterns.md](references/drafting-patterns.md)（完整度基线、拆页、分阶段 `WAIVED_BY_USER`、改旧图/临摹/合图规范）· [gb-standards.md](references/gb-standards.md) · [gb-structural-standards.md](references/gb-structural-standards.md) · [gb50017-checker.md](references/gb50017-checker.md) · [revit-2016-automation.md](references/revit-2016-automation.md) · [opensource-ecosystem.md](references/opensource-ecosystem.md)。

---

## 二、v4.1 强制交付门禁（不可口头跳过）

1. **先建需求台账与图幅预算**：直读用户原始需求建立 `deliverable_checklist.json`（含阶段一未交付项记为 `WAIVED_BY_USER` 并写清范围）；绘前先跑 `sheet-budget --strict`，2D 装箱或占空比超载时**优先拆页或换大标准图幅**，严禁硬塞降比例。
2. **无侵入体检与 `audit_grade` 语义**：即使接手存量脚本改图，出图后也必须跑 `cad_bridge.py inspect --scale <denom> --summary`。
   - 凡 `member_clearance_ok=false`、`broken_dimension_blocks > 0`、`text_out_of_frame > 0`、`text_hatch_collisions > 0`、`steel_concrete_penetrations > 0` 或硬碰撞/审计错 `> 0`，强制 `all_clean=false` 与 `audit_grade=FAIL`；
   - 存在盲区（如 `DIMENSION == 0` 或未识别构件层）时返 `PARTIAL_PASS_WITH_BLIND_SPOTS`，必须在交付说明中如实披露 `skipped_checks` / `blind_spot_notices`。
   - 优先使用原生 `DIMENSION` 实体表达外围总尺寸链；合图必经 `ensure_dimension_geometry()` 防 `*D*` 块丢失。
3. **文件锁与版本防呆**：`convert` / `plot-pdf` 遇 `TARGET_LOCKED` 立即停止并提示用户关闭占用进程，不删不覆写目标，避免生成 `_最终版`/`_定版` 混发。
4. **分册交卷与总闸门**：各分册及独立合图各自先过 `verify-review --strict-blind`，同步更新 `deliverable_checklist.json`，最终联验 `verify-review <manifest> --strict-blind --checklist <checklist.json>` 与 `doc_table_qa.py audit-docx <report.docx> --pdf <report.pdf>` 全绿方可交卷。

---

## 三、视觉能力自适配与单图高清盲审铁律（CAD + 表格/文档通用）

1. **先试看图，真实报错才降级**：严禁预设自己不能看图，严禁用 `--ascii-map` 或 OCR 替代目检。先实调看图工具（`read_file`）；**仅当真实返回不支持图像/拦截二进制报错时**，才标 `UNVERIFIED_NO_VISION` 并附原报错文本，明确声明 `[纯代码 DRC 已过 · 视觉未核验]`。
2. **先看真成品图抓 P0，再补代码复核**：
   - 每次高分辨率只看 **1 张** 整图或局部裁剪图（优先用 `crop --source-image <autocad.png>` / `--source-pdf` 裁切 AutoCAD 真机渲染像素，避免 `matplotlib` 字体替换失真）；
   - 矢量裁剪出现 `cropped_text_warning > 0` 必须外扩裁剪框（`--auto-expand`）重出，严禁带切字签收；
   - 审图必须先客观写出实抄文字（`text_quotes`）与可见几何/版式事实（`geometry_facts`），再判 P0/P1/P2；凭像素无法确证项标 **`未核实`**，随后回查源码坐标与公式数学交叉验真，严禁脑补。
3. **严禁刷绿与假预览**：
   - **严禁用自写脚本批量刷写 `VERIFIED_PASS`**（`verify-review --strict-blind` 会按哈希、写入突发与 Jaccard 相似度拦截）；
   - **严禁用 HTML + 无头浏览器打印替代真实 Word / WPS 分页验收**；Word/PDF 必须走真实导出 + `doc_table_qa.py audit-docx` / `audit` 核查空白页、原生 OMML 与非白底表头。
4. **CAD 裁剪必覆区**：核心密集节点 + 视图标题/轴号气泡区 + 右侧材料/钢筋表及备注列（直至内图框右缘）。

---

## 四、老旧表格保真、工程红线与 6 条实战纪律

1. **老旧表格模板零重写**：改前先看原貌 PNG → `excel_template_guard.py inspect` → `sanitize` 克隆清洗（绝不改原件、清洗 `'??'` 防回退 `MS-Gothic`）→ 仅在副本填值（保留纯白底细黑线与无框表头，严禁刷灰蓝/淡黄底色）→ `autofit-rows`（只增不减）→ `ensure-merged-borders` → 导出 PDF 跑 `doc_table_qa.py audit` + 单图盲审。
2. **同源真源与纯正中文工程语言（`GB/T 50105-2010`）**：力学与几何参数冻结进 `spec.json` 三端同步；禁单线火柴棍、禁浮盒假大样、禁代码标识符与英文工程腔（`Mr_neg`/`M_env`/`w_max`/`Beam`/`Node`/`TODO`/`二轮`/`返工`/本机路径）；`SimSun` 下负号一律用 ASCII `-`（禁 U+2212）。
3. **思考语言分层约束**：分析用户需求、核对国标构造与三维空间关系、编写图注与计算书正文时**强制使用中文思考**，防止国标术语（肢背/肢尖、折断线、附加横向钢筋等）翻译损耗及英文编程腔漏入图纸；仅在编写 Python 脚本与排查代码报错时允许混用英文术语。
4. **分级熔断（3 次即停）**：同一断言/碰撞修改 2 次未优雅通过，或同一报错连续卡住 3 次 → **立即暂停并摊出根因讨论**，严禁硬编码像素偏移凑补丁。
5. **Shell 与只读区防呆**：
   - PowerShell 多步命令必须**逐条核查 `$LASTEXITCODE`**，严禁吞掉非零退出码；
   - 用户目录含单引号时一律写独立 `.py` 执行，严禁 PowerShell `-c` 内联单引号路径；
   - 运行审计与插件脚本统一加 `python -B`（测试加 `-p no:cacheprovider`），防止向只读区或仓库写入 `__pycache__`。
6. **批检省流**：多张图纸批检用 `cad_bridge.py batch-inspect --log-dir` 输出精简摘要。

---

## 五、CLI 速查

```powershell
$py = "python"; $br = ".\scripts\cad_bridge.py"
# 1. 出图前图幅容量与 2D 装箱预校核
& $py -B $br sheet-budget "./out/sheet_budget.json" --strict
# 2. 创建国标底图 / 无侵入深度 DRC 审计 / 批检
& $py -B $br new-gb --sheet A3L --std struct --scale 1 --title "钢屋架施工图" --dwg-no "S-01" --out "./out/base.dxf"
& $py -B $br inspect "./out/drawing.dxf" --scale 20 --summary
& $py -B $br batch-inspect "./out/*.dxf" --log-dir "./out/logs"
# 3. 高倍裁剪（优先映射 AutoCAD 真机 PNG/PDF + 自动防切字）与双闸门联验
& $py -B $br crop --in "./out/drawing.dxf" --source-image "./out/acad_plot.png" --auto-expand --out-dir "./out/crops" --box "node:10,120,160,260"
& $py -B $br verify-checklist "./out/deliverable_checklist.json"
& $py -B $br verify-review "./out/crops/visual_review_manifest.json" --strict-blind --checklist "./out/deliverable_checklist.json"
# 4. AutoCAD 原生转换（含 TARGET_LOCKED 预检）与矢量 PDF 打印
& $py -B $br convert --in "./out/drawing.dxf" --out "./out/drawing.dwg" --version 2018
& $py -B $br plot-pdf --in "./out/drawing.dwg" --out "./out/drawing.pdf" --sheet A3L --layout Model --png-out "./out/pdf.png" --dpi 220
# 5. 老旧 Excel 保真 + Word OMML/PDF 联动双审 + Revit 离线检查
& $py -B .\scripts\excel_template_guard.py sanitize --in "./tpl/old.xlsx" --out "./out/work.xlsx"
& $py -B .\scripts\doc_table_qa.py audit-docx "./out/report.docx" --pdf "./out/report.pdf"
& $py -B .\scripts\doc_table_qa.py audit "./out/final.pdf" --sample-dir "./out/pdf_samples"
& $py -B .\scripts\revit2016_bridge.py check
```
