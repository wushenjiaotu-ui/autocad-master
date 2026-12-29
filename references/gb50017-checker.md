# GB 50017-2017 钢结构验算与开源工具速查

本参考沉淀自只读审计的两个 MIT 开源项目：
- `yuluo554/steel-design-checker`（离线 GB 条款与规则审计库）
- `ulmewix/Steel_Section_Database`（纯 Python 闭式圆弧/直线积分截面特性引擎）

## 一、诚实溯源与可用状态说明

### 1. `yuluo554/steel-design-checker`（已精炼提取 `gb50017_buckling.json`）
- **三源已核实（`verified`，可直接进计算）**：
  - 附录 D **表 D.0.1 ~ D.0.4**（a/b/c/d 四类截面轴心受压稳定系数 $\varphi$，共 **953 个节点**）
  - 附录 D **表 D.0.5** 分段拟合公式系数 $\alpha_1, \alpha_2, \alpha_3$：
    - 当 $\lambda_n \le 0.215$：$\varphi = 1 - \alpha_1 \lambda_n^2$
    - 当 $\lambda_n > 0.215$：$\varphi = \frac{(\alpha_2 + \alpha_3 \lambda_n + \lambda_n^2) - \sqrt{(\alpha_2 + \alpha_3 \lambda_n + \lambda_n^2)^2 - 4\lambda_n^2}}{2\lambda_n^2}$
    - 其中 $\lambda_n = \frac{\lambda}{\pi}\sqrt{\frac{f_y}{E}}$
  - 表值与公式反算最大偏差 `0.00086`（`953/953` 落在 `±0.001` 内）。
  - **已落地**：数据位于 `data/gb50017_buckling.json`，调用 `scripts/gb50017_helper.py` 自动做「查表 + 公式」双路交叉校验。
- **仅定位待核（`located`/`pending`，上游本身拒算）**：
  - 表 4.4.1（钢材强度设计值）、表 4.4.5（焊缝强度设计值）、表 4.4.6（螺栓强度设计值）、式 11.2.1/11.2.2/11.4.1/11.4.2 等在上游仓库均为空值/TBD。
  - **工程纪律**：正式课设计算时，钢材/焊缝/螺栓设计值应以教材/GB 50017-2017 正文核对表为准，禁止把上游仓库中的未核对条目标榜为已验证。

### 2. 设计说明文本核查规则（已内置 `audit_steel_design_notes()`）
| 规则 ID | 对应规范条款 | 核查内容 |
| --- | --- | --- |
| `R-STEEL-GRADE-ANNOTATION` | GB 50017-2017:4.3.2 | 钢材牌号与质量等级字母（如 Q235B / Q355B） |
| `R-STEEL-GRADE-CONSISTENCY` | GB 50017-2017:4.3.2 | 多牌号混用时须分别注明主体与连接板范围 |
| `R-WELD-CLASS-001` | GB 50017-2017:11.1.6 / GB 55006-2021:7.2.3 | 对接焊缝必须注明一/二/三级质量等级 |
| `R-WELD-ELECTRODE` | GB 50017-2017:4.3.6 | 角焊缝必须注明匹配焊条型号（如 Q235 用 E43） |
| `R-SLIP-SURFACE-MU` | JGJ 82-2011:6.2.6 / GB 50017-2017:11.4.2 | 高强螺栓摩擦型连接须写明摩擦面处理与抗滑移系数 μ |
| `R-FIRE-COATING` | GB 55006-2021:6.3.3 | 除锈等级（如 Sa2.5）、涂层体系与干膜厚度 |
| `R-HIGH-TEMP-PROTECTION` | GB 50017-2017:18.3.3 | 高于 100℃ 环境必须注明温度作用验算与防护措施 |

## 二、`ulmewix/Steel_Section_Database` 与 GB/T 706-2016 对比
- **关键核查结论**：该开源库的 CSV 型材表是**欧洲标准 EN 10056-1 / DIN 1028**（如 `L40x40x4`, `L60x60x6`, `L120x120x10`），**不等同于国标 GB/T 706-2016**（缺少 `L45`, `L56`, `L63`, `L75x6`, `L100x8`, `L110x8`, `L125`, `L140x10`, `L100x63`, `L125x80`, `L140x90`, `L160x100` 等常见钢屋架角钢）。
- **真正有价值的复用部分**：其 `section_properties/` 纯 Python **闭式几何积分引擎**（直线+圆弧精确解析积分，零离散误差、零第三方依赖）。
- **已落地**：已将 MIT 许可核心模块精简放入 `scripts/section_properties/`，并在 `scripts/steel_section_helper.py` 中配好常用 **GB/T 706-2016** 等边/不等边角钢尺寸与内圆弧半径 $r$（边端 $r_1 = t/3$），支持一键输出单角钢与双角钢背靠背组合（含节点板间隙 `t_g`）的精确 `A, kg/m, z0, Ix, Iy, ix, iy, i_min`。

## 三、`concrete-properties`（混凝土课设交叉复核）
- 用途：在《钢筋混凝土单向板肋梁楼盖设计》中，除手算/GB 50010-2010 正截面配筋公式外，用于交叉复核主梁/次梁 T 形或矩形截面的：
  - 未裂/开裂截面惯性矩 $I_0 / I_{cr}$ 与中性轴位置
  - 弯矩-曲率曲线（$M-\kappa$）与开裂弯矩 $M_{cr}$
  - 极限承载力 $M_u$ 及受压区应力分布图（可视化插入计算书）
- 注意：`concreteproperties` 采用本构应力-应变曲线通用分析（并非自带 GB 50010 查表），使用时应按 GB 50010 输入 $E_c$、$f_c$、$f_t$、$f_y$、$E_s$，结果用于**与国标公式互相验证**。
