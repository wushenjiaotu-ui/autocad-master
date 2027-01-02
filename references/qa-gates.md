# AutoCAD Master v4.1 确定性门禁、Schema 与构造断言手册

本文档承接 `SKILL.md` 下沉的 v4.1 详细质量门禁契约、JSON Schema、构造硬断言签名及无侵入审计口径，供绘图脚本编写、独立盲审与联调验收查阅。

---

## 一、`cad_bridge.py inspect` 分级结论与深水区补盲契约

### 1.1 `all_clean` 与 `audit_grade` 分级语义
- `drawing_clean`：图形/文字/图框/字体/DXF 审计结论（要求 `audit_errors == 0`、`duplicate_lines == 0`、`zero_length_lines == 0`、`fake_dimensions == 0`、`text_overlaps == 0`、`text_line_collisions == 0`、`text_out_of_frame == 0`、`text_hatch_collisions == 0`、`non_windows_fonts == 0`）。
- `structure_clean`：构件与标注结构完整性结论（要求 `broken_dimension_blocks == 0`、`steel_concrete_penetrations == 0` 且 `member_clearance_ok is not False`）。
- `all_clean`：
  - 凡存在 `member_clearance_ok is False`、`broken_dimension_blocks > 0`、`text_out_of_frame > 0`、`text_hatch_collisions > 0`、`steel_concrete_penetrations > 0` 或任一硬碰撞/审计错 `> 0`，**强制 `all_clean = False`、`audit_grade = "FAIL"`**；
  - 对无硬缺陷但存在盲区（如 `DIMENSION == 0` 或 `member_clearance_checked is False`）的合法旧图，不误杀 `all_clean`，但显式返回 `audit_grade = "PARTIAL_PASS_WITH_BLIND_SPOTS"` 与 `verified_complete = False`，并在 `blind_spot_notices` 中披露。
  - 仅当无硬缺陷且无盲区时返回 `audit_grade = "FULL_PASS"` 与 `verified_complete = True`。

### 1.2 无侵入 DXF 深水区检查项（`dxf_deep_audit.py` + `cad_bridge.py`）
1. **递归 `INSERT` 块展开**：合图文件若以块引用挂载子图，`inspect` 自动递归展开全部嵌套块实体参与文字、线条、标注与净距统计。
2. **`broken_dimension_blocks`（阻断门）**：在 `doc.audit()` 之前扫描全部 `DIMENSION` 实体的 `*D*` 匿名几何块；丢失或为空直接判 `FAIL`（合图时使用 `cad_layout_helper.ensure_dimension_geometry(doc)` / `merge_dxf_panels()` 自动重建）。
3. **`*D*` 标注文字碰撞**：`dimension_text_collisions` 审计原生标注块内尺寸数字与结构线/引线/邻近尺寸线的碰撞。
4. **TTF 实绘字宽与图框出界**：对 `simsun`/`simhei`/`msyh`/`simfang`/`simkai` 等 Windows 中文字体启用 `1.40×h` CJK/全角/圆圈数字、`0.78×h` 大写、`0.66×h` 小写/数字标定系数（SHX 保持 `1.05×h / 0.62×h`）；输出硬碰撞 `text_line_collisions`（内缩 3%）、擦边预警 `text_line_near_hits`（零内缩 `< 0.15×h`）与 `text_out_of_frame`（越过内图框右/下边界）。
5. **非 Windows 字体与 `HATCH` 禁区 / 跨层穿模**：
   - `non_windows_fonts`：拦截 `LiberationMono` / `OpenSans` / `DejaVu` 等非 Windows 字体，防真机 AutoCAD 强制替换 `simplex.shx` 错位；
   - `text_hatch_collisions`：面积护栏 `10 mm² <= area <= 0.40 * sheet_area` 内重叠 `> 12%` 触发；
   - `steel_concrete_penetrations`：检测钢构件线条穿透混凝土/支承 `HATCH` 内部。
6. **构件净距比例换算**：支持 `--scale <denom>`（默认最小纸面净距 `15.0 / scale_denom`），无法识别构件层时在 `blind_spot_notices` 显式披露。
7. **`engineering_lint` 扩展**：扫描文件名泄露（`*.json`/`*.py`/`*.dxf`/`*.dwg`）、代码变量名（`snake_case`、白名单豁免图框/样式名）、代码等号（`hf=8` 等）、过程词（`二轮`/`返工`/`由图名.*拆分`）、按前缀类别分列的板厚顺序不一致，以及 `duplicate_legend_symbol`。
8. **`recommended_helpers`**：`inspect` 尾注按图纸特征提示必调助手，防止长会话压缩后遗忘确定性助手。

---

## 二、图幅物理容量预校核（`cad_layout_helper.py` + `sheet-budget`）

- 函数：`check_sheet_capacity(sheet_size, views, margins=None)`，CLI：`cad_bridge.py sheet-budget <budget.json> --strict`。
- 内置国标标准图幅（`A0`~`A4` 横/竖）与标准比例序列 `[1,2,5,10,15,20,25,30,40,50,60,100,150,200,500,600]`。
- 支持双比例视图（`scale_x` / `scale_y`）、标注预留边距（`pad_w` / `pad_h`）、`min_border_margin_mm`（`< 4.0 mm` 报 `BORDER_TOO_TIGHT`）与多行大样行距校核（`row_pitch_mm >= bar_h + 2*text_h + 3.5`）。
- 除面积占空比（`> 0.78` → `RECOMMEND_SPLIT_SHEET`、`0.65~0.78` → `TIGHT_LAYOUT`、`<= 0.65` → `OK`）外，强制执行确定性 **2D 矩形货架装箱（`can_pack_2d`）**；二维物理摆不下时直接返回 `CANNOT_PACK_2D` / `RECOMMEND_SPLIT_SHEET` 且 `strict_ok = False`。

---

## 三、需求逐条核销门禁（`deliverable_checklist.json`）

- CLI：`cad_bridge.py verify-checklist <checklist.json>` 或联合校验 `cad_bridge.py verify-review <manifest.json> --checklist <checklist.json>`（底层由 `scripts/checklist_guard.py` 执行）。
- 标准条目字段：

```json
{
  "project": "示例工程名称",
  "items": [
    {
      "id": "REQ-01",
      "source_clause": "任务书 2.1",
      "requirement": "屋架几何尺寸与杆件内力图（1:20 / 1:10）",
      "category": "drawing",
      "required_scale": "1:20",
      "target_sheet": "S-01",
      "target_view": "屋架总立面",
      "status": "IMPLEMENTED",
      "actual_scale": "1:20",
      "scale_deviation_note": "",
      "evidence_file": "./out/S-01.dxf",
      "evidence_detail": "已完成 A3L 屋架总立面与双比例节点板绘制，inspect 零硬缺陷",
      "waiver_reason": ""
    }
  ]
}
```

- **拦截规则**：
  - `status` 统一 `.strip().upper()`；合法值仅 `IMPLEMENTED` / `WAIVED_BY_USER`（残留 `PLANNED`/`MISSING` 或空清单均 `exit 1`）。
  - `IMPLEMENTED` 必验：`evidence_file` 真实存在且非空（二进制文件判 `size > 0`，文本文件判去空白后非空）；`evidence_detail` ≥ 10 字且非空话敷衍词（`ok`/`done`/`完成`/`略`/`已查` 等）；`actual_scale != required_scale` 时必有实质 `scale_deviation_note`。
  - `WAIVED_BY_USER` 必验：`waiver_reason` ≥ 10 字，写清用户明确同意豁免的范围与阶段边界。

---

## 四、视觉复核溯源与防刷绿门禁（`crop` + `verify-review`）

1. **`crop` 增强**：
   - 自动向 `visual_review_manifest.json` 写入 `image_sha256`、`generated_at`、`crop_box`（可选 `--source-script <script.py>` 记录脚本修改时间）；
   - 启用标定字宽计算完整文字外框，跨裁剪框边界即报 `cropped_text_warning`（支持 `--auto-expand` 自动外扩 `max(5 mm, 0.5×h)`）；
   - 支持 `--source-image <official.png>` 或 `--source-pdf <official.pdf>` 配合 `--dxf`，按图框外包盒线性映射直接裁切 AutoCAD 真机像素，彻底规避 `matplotlib` 字体替换失真。
2. **`verify-review [--strict-blind] [--checklist <file>]`**：
   - 核验磁盘 PNG 当前 SHA256 与清单记录一致（不一致报 `image_hash_mismatch`；旧清单无哈希给 `legacy_no_hash` 警告）；
   - `--strict-blind` 模式要求：结构化 `text_quotes`（≥2 条图面实抄文本）、`geometry_facts`（≥20 字）、`reviewer_role`（自审输出 `SELF_REVIEW_WARNING`）、`total >= 4` 时启用 `SUSPECT_BATCH_STAMPING`（拦截 2 秒内全量突发写入或 >50% 条目 Jaccard 相似度 >0.78），以及可选 `source_script` 新鲜度校验（`export_mtime >= script_mtime`）。
3. **`convert` 文件锁防呆**：Windows 下调用 `accoreconsole` 前先检测目标 `.dwg` 锁定状态；锁定时返回 `error_code = "TARGET_LOCKED"` 且不删不覆写目标，并列出同目录同名旧变体，杜绝多份“最终版”混发。

---

## 五、结构 Helper 确定性构造硬断言索引

### 5.1 `scripts/gb50017_helper.py`（`GB 50017-2017`）
- `design_strength_gb50017(steel, thickness_mm)`：兼容 `[A-E]` 质量等级后缀（`Q235B`/`Q355B`/`Q345D`）；`Q235` 表 4.4.1 厚度分档为 `(215, 205, 200, 200, 200)` MPa（`>40~100 mm` 为 `200 MPa`）。
- `check_axial_force(steel, thickness_mm, N_kN, A_mm2, ..., tension_lambda_limit=350.0)`：`N > 0` 按受拉毛截面强度 + 长细比 `[λ]` 校核（桁架/吊车工况按规范传 `250/300`）；`N < 0` 复用稳定系数 `φ` 整体稳定验算；返回均带 `"standard_ref": "GB 50017-2017"`。

### 5.2 `scripts/steel_truss_helper.py`（16 项几何与构造断言）
- 原有 6 项详图硬断言（油墨净距包络、屋脊缩进、邻杆净距 `>=20 mm`、连续杆件折断线、焊缝引线避杆、立面/断面同源投影）+ v4.1 新增 10 项纯函数断言：
  1. `assert_node_topology()`：核对实绘杆件集合 == `spec` 节点汇交杆件集合 + 跨图同一弦杆 `back_side` 肢背朝向一致；
  2. `assert_unequal_angle_section_orientation()`：短肢相并双角钢剖面满足 `总宽 = 2×长肢 + 板厚 > 高度 = 短肢`；
  3. `assert_support_elevation_clearance()`：支座下弦底缘 ≥ 底板顶面且加劲肋不与弦杆实体相交；
  4. `assert_weld_arrow_on_seam()`：焊缝箭头尖端落于真实重合焊缝段 `<= 1.0 mm`（实尺）以内；
  5. `assert_stiffener_cope_orientation()`：加劲肋顶边宽 ≥ `10 mm` 且切角边距底部内角焊缝交点最近；
  6. `assert_splice_weld_gap_deduction()`：拼接缝每侧焊缝 `<= (L_plate - gap) / 2` 且左右各自独立扣除 `2*hf`；
  7. `assert_member_embedment_length()`：杆件伸入节点板长度 `>= lw + 2*hf` 且焊缝端距板边 `>= 15 mm`；
  8. `assert_support_gusset_stiffener_height_sync()`：支座节点板立面、加劲肋简图、侧剖面与附注文字四处高度一致；
  9. `assert_anchor_washer_clearance()`：底板外缘至加劲肋外端净空容纳锚栓垫板且不悬出底板、两邻边计算半宽与实际底板宽一致；
  10. `assert_purlinless_ridge_and_weld_symbols()`：无檩屋脊节点板顶缘不高于上弦肢背顶面 + 折断线与双/单面角焊缝符号一致性校验。

### 5.3 `scripts/gb50010_helper.py`（`GB 50010-2010(2015)`）
- `compute_bent_bar_segments()` + `assert_elevation_detail_bar_sync()`：由单一 `spec` 底部起弯点与 `bend_dx` 推导出顶部折点与各段精确长度，立面图与纵向钢筋展开大样逐段坐标断言，显式拦截“左减右加总长守恒”造假。

---

## 六、Word 计算书与 PDF 联动双审规则（`scripts/doc_table_qa.py`）

- CLI：`doc_table_qa.py audit-docx <report.docx> [--stale-token ...] [--pdf <report.pdf>]`。
- **防误报 `NON_NATIVE_FORMULA`**：仅当段落同时含算式运算符（`=`/`≤`/`≥`/`×`/`÷`/`≠`/`±`/`<=`/`>=`）+ 非白名单上下标 run + `m:oMath == 0` 时判红灯；白名单放行参考文献上标 `^\[\d+(?:[-,–]\d+)*\]$` 与工程单位/科学计数幂次（`m²`/`mm⁴`/`cm⁴`/`10ⁿ`）；无运算符的孤立变量下标（如 `f_y`/`L_0`）降级 `info` 不拦截。
- **核心拦截与告警**：
  - `ZERO_OMML_EQUATIONS`：全文 `>= 3` 处算式段落且 `omml_equations == 0` 时阻断，引导改用 `docx_math_helper.py`；
  - `SHADED_TABLE_HEADER`：扫描表格 `w:shd` 非白底灰蓝/浅黄填充给出告警；
  - `LOCAL_PATH_LEAK` / `PROCESS_WORD_LEAK`：同步在 DOCX 与 PDF 中拦截 `C:\Users\...` / `E:\...` 绝对路径及 `交接文档`、`按用户要求`、`未闭合`、`不得发布施工版` 等内部过程词；
  - `BLANK_PAGE`：PDF `structure_audit()` 拦截除页眉/页脚页码外无任何正文与图表的整页空白页。
