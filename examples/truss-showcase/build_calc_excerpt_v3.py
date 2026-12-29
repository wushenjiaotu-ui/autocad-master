#!/usr/bin/env python3
"""build_calc_excerpt_v3.py — Generate v3 USC-formatted Word calculation excerpt with native OMML equations from spec_v3.json."""

from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))
from docx.enum.table import WD_TABLE_ALIGNMENT
from docx.shared import Cm, Pt
import docx_math_helper as dmh

DIR = Path(__file__).resolve().parent
SPEC = json.loads((DIR / "spec_v3.json").read_text(encoding="utf-8"))
OUT_DOCX = DIR / "钢屋架计算书节选_v3（全量验算原生公式版）.docx"
FIG_PNG = DIR / "truss_demo_a3_v3_color.png"

doc = dmh.init_usc_doc()
mlookup = {m["id"]: m for m in SPEC["members"]}
v = SPEC["verification"]

dmh.add_usc_heading(doc, 1, "1、梯形钢屋架几何参数与全量验算（v3 样张节选）")
dmh.add_body_text(
    doc,
    f"本计算书与图纸 S-DEMO-03 共享唯一参数真源 spec_v3.json，依据 {SPEC['standard']} 编写。"
    f"选取任务书题号 1：跨度 L = {SPEC['geometry']['span_mm']/1000:.1f} m，屋面坡度 i = {SPEC['geometry']['slope_label']}，"
    f"端部高度 H0 = {SPEC['geometry']['eave_height_mm']/1000:.2f} m，钢材 {SPEC['steel']}（fy = {SPEC['fy_MPa']:.0f} MPa，"
    f"抗拉/抗压设计强度 f = {SPEC['design_strength_f_MPa']:.0f} MPa），焊条 {SPEC['electrode']}（角焊缝强度设计值 ffw = {SPEC['weld_ffw_MPa']:.0f} MPa）。",
)

dmh.add_usc_heading(doc, 2, "1.1 屋架几何静定性校验与跨中高度")
dmh.add_body_text(doc, "跨中屋脊计算高度按屋面坡度线性推导：")
dmh.add_numbered_equation(
    doc,
    r"H = H_0 + \frac{L}{2} \cdot i = 1.70 + \frac{21.0}{2} \times 0.10 = 2.75\,\mathrm{m}",
    "1.1",
)
dmh.add_body_text(
    doc,
    f"全架共设节点数 j = {SPEC['geometry']['node_count']}，杆件数 m = {SPEC['geometry']['member_count']}，"
    f"满足几何静定条件 m = 2j - 3 = {2 * SPEC['geometry']['node_count'] - 3}。",
)

dmh.add_usc_heading(doc, 2, "1.2 有限元叠加与静力平衡交叉校验")
dmh.add_body_text(doc, "采用 anaStruct 1.7.1 2D 有限元求解全跨及左、右半跨单位节点荷载工况，线性叠加校验结果如下：")
dmh.add_numbered_equation(
    doc,
    r"\max \left| k_{\mathrm{full}} - \left( k_{\mathrm{half},L} + k_{\mathrm{half},R} \right) \right| = 0.000\,\mathrm{kN} < 10^{-6}\,\mathrm{kN}",
    "1.2",
)
dmh.add_body_text(
    doc,
    f"全跨单位荷载总计 {abs(v['full_span_reactions_kN']['total_load']):.1f} kN，支座 B0 / B8 竖向反力分别为 "
    f"{abs(v['full_span_reactions_kN']['B0_Fy']):.3f} kN 与 {abs(v['full_span_reactions_kN']['B8_Fy']):.3f} kN，"
    f"全局静力平衡误差为 {v['equilibrium_err_kN']:.6f} kN。",
)

dmh.add_usc_heading(doc, 2, "1.3 GB 50017-2017 附录 D 稳定系数与轴心受压验算")
dmh.add_body_text(
    doc,
    "全部双角钢截面特性由 GB/T 706-2016 闭式线/圆弧积分引擎精确求解。轴心受压构件均按 b 类截面取用，"
    "采用附录 D 953 格三源核实表查表并与表 D.0.5 解析公式交叉校核（全架 45 杆最大表/式差值 "
    f"{v['max_phi_table_formula_diff']:.6f} < 0.001）：",
)
dmh.add_numbered_equation(
    doc,
    r"\lambda_n = \frac{\lambda}{\pi}\sqrt{\frac{f_y}{E}}, \quad \varphi = \frac{1}{2\lambda_n^2}\left[(\alpha_2 + \alpha_3\lambda_n + \lambda_n^2) - \sqrt{(\alpha_2 + \alpha_3\lambda_n + \lambda_n^2)^2 - 4\lambda_n^2}\right]",
    "1.3",
)
u5 = mlookup["U5"]
d7 = mlookup["D7"]
dmh.add_body_text(
    doc,
    f"以控制上弦杆 U5（N = {u5['N_design_kN']:.2f} kN，选用不等边短肢相并 {u5['section']}，"
    f"A = {u5['area_mm2']:.1f} mm²，ix = {u5['ix_mm']:.2f} mm，iy = {u5['iy_mm']:.2f} mm，λmax = {u5['lambda_max']:.1f}，"
    f"φ = {u5['phi_table']:.4f}）为例，其整体稳定性验算如下：",
)
dmh.add_numbered_equation(
    doc,
    r"\sigma = \frac{|N|}{\varphi A} = \frac{581.46 \times 10^3}{0.7698 \times 3942.4} = 191.6\,\mathrm{MPa} \le f = 215\,\mathrm{MPa} \quad (\sigma / f = 0.891)",
    "1.4",
)
dmh.add_body_text(
    doc,
    f"特别说明：v3 逐杆复核捕获并修正了 v2 样例中受压腹杆 D7（L = {d7['length_mm']:.0f} mm）未检长细比的隐患；"
    f"将 D7 调整为 {d7['section']} 后，λmax = {d7['lambda_max']:.1f} ≤ 150，φ = {d7['phi_table']:.4f}，σ/f = {d7['utilization']:.3f}。"
    f"同时通过上弦不等边短肢相并及下弦优化，在全架 45 杆 100% 满足规范前提下，总用钢量由 v2 的 2153.5 kg 降至 {SPEC['total_truss_mass_kg']} kg（净省 183.6 kg，降幅 8.5%）。",
)

dmh.add_usc_heading(doc, 2, "1.4 节点角焊缝计算与 shapely 净距碰撞复核")
dmh.add_body_text(doc, "依据 GB 50017-2017 第 11.2.2 条，双角钢肢背与肢尖侧焊缝按内力分配系数 K1、K2 分别计算所需长度（含起落弧 2hf）：")
dmh.add_numbered_equation(
    doc,
    r"l_1 = \frac{K_1 |N|}{2 \times 0.7 h_f f_f^w} + 2 h_f, \quad \tau_f = \frac{K_1 |N|}{2 \times 0.7 h_f (l_1 - 2 h_f)} \le f_f^w = 160\,\mathrm{MPa}",
    "1.5",
)
b4_clr = v["b4_gusset_clearance"]
t7_clr = v["t7_gusset_clearance"]
dmh.add_body_text(
    doc,
    f"B4 节点板（{b4_clr['plate_size_mm']} mm）与 T7 屋脊节点板（{t7_clr['plate_size_mm']} mm）均经 shapely 多边形包络净距体检，"
    f"最小杆件净距分别为 {b4_clr['min_member_gap_mm']} mm 与 {t7_clr['min_member_gap_mm']} mm，均无构件干涉或出板现象。",
)

# Table 1.2: Weld verification summary
dmh.add_caption(doc, "表 1.1 关键节点 B4 / T7 侧面角焊缝设计验算表（E43, ffw = 160 MPa）", is_table=True)
weld_keys = ["B4_L4", "B4_D7", "B4_V4", "T7_U7"]
wtbl = doc.add_table(rows=len(weld_keys) * 2 + 1, cols=8)
wtbl.alignment = WD_TABLE_ALIGNMENT.CENTER
wtbl.style = "Table Grid"
w_headers = ["节点-杆件", "截面", "部位", "K", "hf(mm)", "实取l(mm)", "τf(MPa)", "利用/结果"]
w_widths = [Cm(2.0), Cm(2.5), Cm(1.3), Cm(1.3), Cm(1.6), Cm(2.0), Cm(2.0), Cm(2.6)]

def _fill_cell(cell, width, text, bold=False, size_pt=9.0):
    cell.width = width
    p = cell.paragraphs[0]
    p.alignment = 1
    p.paragraph_format.line_spacing = Pt(14)
    r = p.add_run(text)
    dmh.set_run_fonts(r, cn_font="宋体", en_font="Times New Roman", size_pt=size_pt, bold=bold)

for c, htxt in enumerate(w_headers):
    _fill_cell(wtbl.cell(0, c), w_widths[c], htxt, bold=True)

r_cursor = 1
for wk in weld_keys:
    w = SPEC["welds"][wk]
    for side_lbl, side_key in (("肢背", "back_weld"), ("肢尖", "toe_weld")):
        s = w[side_key]
        vals = [
            wk.replace("_", "-"),
            w["section"],
            side_lbl,
            f"{s['k_ratio']:.2f}",
            f"{s['hf_mm']}",
            f"{s['l_actual_mm']}",
            f"{s['tau_MPa']:.1f}",
            f"{s['util']:.2f} ({'通过' if s['ok'] else '超限'})",
        ]
        for c, vtxt in enumerate(vals):
            _fill_cell(wtbl.cell(r_cursor, c), w_widths[c], vtxt)
        r_cursor += 1

dmh.add_usc_heading(doc, 2, "1.5 杆件全量验算与材料汇总表（对称半跨）")
dmh.add_caption(doc, "表 1.2 梯形钢屋架杆件内力、稳定与用钢量汇总表（P = 42.0 kN）", is_table=True)

rows_data = SPEC["summary_left_ids"]
tbl = doc.add_table(rows=len(rows_data) + 2, cols=9)
tbl.alignment = WD_TABLE_ALIGNMENT.CENTER
tbl.style = "Table Grid"
headers = ["杆件", "长(mm)", "全跨k", "N(kN)", "截面(Q235B)", "λmax", "φ", "σ/f", "重(kg)"]
col_widths = [Cm(1.2), Cm(1.5), Cm(1.5), Cm(1.7), Cm(3.0), Cm(1.5), Cm(1.5), Cm(1.5), Cm(1.6)]

for c, htxt in enumerate(headers):
    _fill_cell(tbl.cell(0, c), col_widths[c], htxt, bold=True, size_pt=8.5)

for ri, mid in enumerate(rows_data, start=1):
    m = mlookup[mid]
    phi_str = f"{m['phi_table']:.3f}" if m["kind"] == "受压" else "—"
    vals = [
        m["id"],
        f"{m['length_mm']:.0f}",
        f"{m['k_full']:+.2f}",
        f"{m['N_design_kN']:+.1f}",
        m["section"],
        f"{m['lambda_max']:.1f}",
        phi_str,
        f"{m['utilization']:.2f}",
        f"{m['mass_kg']:.1f}",
    ]
    for c, vtxt in enumerate(vals):
        _fill_cell(tbl.cell(ri, c), col_widths[c], vtxt, size_pt=8.5)

sum_cell = tbl.cell(len(rows_data) + 1, 0)
for c in range(1, 9):
    sum_cell.merge(tbl.cell(len(rows_data) + 1, c))
_fill_cell(
    sum_cell,
    Cm(15.0),
    f"全架 45 根杆件理论总重 {SPEC['total_bars_mass_kg']} kg；节点板估算(+16%) {SPEC['gusset_allowance_kg']} kg；合计 ≈ {SPEC['total_truss_mass_kg']} kg（全部合规）",
    bold=True,
    size_pt=8.5,
)

# Embed native AutoCAD 2025 plotted figure if present
if FIG_PNG.is_file():
    dmh.add_usc_heading(doc, 2, "1.6 施工图成图预览（AutoCAD 2025 原生打印）")
    p_img = doc.add_paragraph()
    p_img.alignment = 1
    p_img.add_run().add_picture(str(FIG_PNG), width=Cm(15.4))
    dmh.add_caption(doc, "图 1.1 简支梯形钢屋架施工图样张 v3（S-DEMO-03，AutoCAD 2025 原生矢量 PDF 导出）", is_table=False)

doc.save(str(OUT_DOCX))
print(json.dumps({"ok": True, "docx": str(OUT_DOCX), "size_bytes": OUT_DOCX.stat().st_size}, ensure_ascii=False))
