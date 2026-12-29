# 开源项目全景清单与 AI 自主装配说明书

本文档面向本地 AI 助手（DeepSeek / Cursor / Trae 等），完整列明本工程制图与课程设计体系所依赖的所有**开源项目来源、仓库地址、PyPI 包名、版本兼容边界、装配步骤与踩坑指南**。如果目标电脑缺依赖，或需要扩展新功能，AI 可直接按本清单自行查询、安装与装配。

---

## 一、一键安装基准命令（Python 3.10 ~ 3.12，64 位）

国内网络环境强烈建议统一走清华 PyPI 镜像：

```powershell
# 1. 创建独立虚拟环境（推荐放在技能目录或项目目录的 .venv）
python -m venv .venv

# 2. 升级 pip 并安装全部核心库
.\.venv\Scripts\python.exe -m pip install --upgrade pip -i https://pypi.tuna.tsinghua.edu.cn/simple
.\.venv\Scripts\python.exe -m pip install -i https://pypi.tuna.tsinghua.edu.cn/simple `
  ezdxf shapely matplotlib pillow fonttools numpy scipy anastruct pymupdf `
  python-docx lxml latex2mathml mathml2omml

# 3. 可选：混凝土/任意截面精细复核（安装失败不影响主流程）
.\.venv\Scripts\python.exe -m pip install -i https://pypi.tuna.tsinghua.edu.cn/simple `
  sectionproperties concreteproperties
```

---

## 二、2D CAD 制图与空间几何审计开源栈

| 开源项目 | PyPI 包名 | 官方 GitHub / 文档地址 | 在本工作流中的职责 | 关键避坑与装配要点 |
| --- | --- | --- | --- | --- |
| **ezdxf** | `ezdxf` | `https://github.com/mozman/ezdxf` | 纯 Python 读写、创建、审计 AutoCAD DXF（原生支持 R2010 / R2018）及白底渲染后端 | 1) AutoCAD 2018 原生对应 `ezdxf.new("R2018")`；2) 必须显式写入 `$INSUNITS = 4`（毫米）与 TrueType 中文字体扩展元数据（`simsun.ttc`），否则 AutoCAD 打开易回退乱码；3) 写完尺寸标注必须调用 `dim.render()`。 |
| **Shapely** | `shapely` | `https://github.com/shapely/shapely` | 2D 几何拓扑运算与 `STRtree` 空间索引 | 用于三大核心检查：① `cad_bridge.py inspect` 的自相交与文字压线检测；② `cad_layout_helper.py` 的标注自动避让布局；③ 钢屋架节点板包容检查、钢筋净距/保护层几何校验。需 `>=2.0.0`。 |
| **Matplotlib** + **Pillow** + **fontTools** | `matplotlib` `pillow` `fonttools` | `https://github.com/matplotlib/matplotlib` | 配合 `ezdxf.addons.drawing` 在无 AutoCAD 情况下渲染 220+ DPI 白底工程预览 PNG | 必须显式注册 Windows 宋体 `simsun.ttc` / 黑体 `simhei.ttf`（参见 `cad_bridge.py` 内 `_configure_cjk_matplotlib`），避免中文变方框豆腐块。 |
| **PyMuPDF (fitz)** | `pymupdf` | `https://github.com/pymupdf/PyMuPDF` | 将 AutoCAD `-PLOT` 打印出的真矢量 PDF 极速光栅化为高分辨率 PNG | 用于验收最终交付的矢量 PDF 页面，检查线宽、`.ctb` 灰度/黑白打印效果与页边距裁切。 |

### 本机 AutoCAD 2018 无界面内核（非开源，随本机 AutoCAD 自带）
- **核心程序**：`accoreconsole.exe`（位于 AutoCAD 2018 安装目录，如 `C:\Program Files\Autodesk\AutoCAD 2018\accoreconsole.exe`）。
- **核心价值**：无需打开 AutoCAD 图形界面、零鼠标模拟，毫秒级批处理执行 `DXF ↔ DWG` 无损互转、执行 `.scr` / AutoLISP 脚本、调用 `_-PLOT` + `DWG To PDF.pc3` + `monochrome.ctb` 打印国标真矢量 PDF。
- **装配方法**：运行 `scripts/check_env.py --write-config` 自动从 Windows 注册表与盘符探测并写入 `env_config.json`，或设置环境变量 `ACCORE_PATH`。

---

## 三、结构力学计算与国标验算开源栈

| 开源项目 | PyPI / 源码来源 | 官方 GitHub 地址 | 在本工作流中的职责 | 关键避坑与装配要点 |
| --- | --- | --- | --- | --- |
| **anaStruct** | `anastruct` | `https://github.com/ritchie46/anaStruct` | 2D 平面桁架（屋架）、刚架、连续梁（单向板次梁/主梁）有限元内力与位移分析 | 专门用来对钢屋架各杆轴力、连续梁弯矩/剪力包络进行程序化计算，与教材解析法交叉核验后写入 `spec.json`。 |
| **NumPy / SciPy** | `numpy` `scipy` | `https://github.com/numpy/numpy` | 矩阵计算、插值、优化求解与数据验证 | 支撑 `anastruct`、`shapely` 以及连续梁活载最不利布置包络计算。 |
| **Steel_Section_Database**（MIT） | 已精简内嵌至 `scripts/section_properties/` | `https://github.com/ulmewix/Steel_Section_Database` | 纯 Python 闭式直线+圆弧积分截面特性引擎（零网格离散误差） | **重要避坑**：上游仓库自带的 CSV 表是欧洲 EN 10056-1 标准，**不等于国标 GB/T 706-2016**！本包仅复用其 MIT 闭式积分数学内核，并在 `scripts/steel_section_helper.py` 中补充了国标 GB/T 706-2016 等边/不等边角钢尺寸库。 |
| **steel-design-checker**（MIT） | 已核实提取至 `data/gb50017_buckling.json` | `https://github.com/yuluo554/steel-design-checker` | 提供 GB 50017-2017 附录 D 稳定系数 $\varphi$ 953 格三源核实表与设计说明规则思路 | **重要避坑**：上游仓库中表 4.4.1/4.4.5/4.4.6 强度设计值为待核/空值，**不可直接引用未核实条目**；本包仅保留已三源核实的附录 D 稳定系数，并内置表 D.0.5 公式双路交叉校验（`scripts/gb50017_helper.py`）。 |
| **concreteproperties** + **sectionproperties** | `concreteproperties` `sectionproperties` | `https://github.com/robbievanleeuwen/concrete-properties` | 钢筋混凝土矩形/T形/任意截面弯矩-曲率分析、开裂弯矩 $M_{cr}$ 与极限承载力 $M_u$ 交叉验证 | 非国标查表库，需按 GB 50010 输入材料本构参数（$f_c, f_t, E_c, f_y, E_s$），用作国标公式手算结果的独立第二视角校验。属于可选包。 |

---

## 四、Word 原生公式计算书开源栈

| 开源项目 | PyPI 包名 | 官方 GitHub 地址 | 在本工作流中的职责 | 关键避坑与装配要点 |
| --- | --- | --- | --- | --- |
| **python-docx** | `python-docx` | `https://github.com/python-openxml/python-docx` | 生成标准 `.docx` 课程设计计算书、多级标题、三线表/材料表、插图与页眉页脚 | 必须同时设置 `w:ascii` / `w:hAnsi`（Times New Roman）与 `w:eastAsia`（宋体/黑体），否则 WPS 与 Word 字体容易错乱（已封装在 `scripts/docx_math_helper.py`）。 |
| **latex2mathml** | `latex2mathml` | `https://github.com/roniemartinez/latex2mathml` | 将标准 LaTeX 公式转为 MathML | 纯 Python 零外部依赖，配合下文 XSLT 或 `mathml2omml` 产出 Word 原生公式。 |
| **lxml** | `lxml` | `https://github.com/lxml/lxml` | 执行 Office `MML2OMML.XSL` 转换与底层 OOXML 操作 | 若本机装了 Microsoft Office，自动调用官方 `MML2OMML.XSL` 效果最佳。 |
| **mathml2omml** | `mathml2omml` | `https://github.com/twardoch/mathml2omml` | **纯 Python** 将 MathML 转为 Word OMML XML | **纯 WPS 电脑救星**：当目标电脑只装了 WPS、找不到 Microsoft Office `MML2OMML.XSL` 时，`scripts/docx_math_helper.py` 会自动回退到此纯 Python 引擎，照样产出可双击编辑的原生 Word 公式！ |

---

## 五、Revit 2016 自动化开源生态与版本兼容边界

> **红线提示**：Revit 2016 运行在 `.NET Framework 4.5.2` 上，API 较老。以下开源项目的**最新版本均不支持 Revit 2016**，AI 切勿盲目安装最新版导致 Revit 启动报错或闪退！

| 开源工具 | 官方 GitHub 地址 | Revit 2016 兼容状态 | 推荐做法 / 装配指引 |
| --- | --- | --- | --- |
| **Revit 2016 内置宏管理器（SharpDevelop C#）** | Revit 2016 原生自带（管理 → 宏管理器） | **100% 原生兼容（强烈首选）** | 零外部插件安装！AI 直接生成符合 Revit 2016 API（`DisplayUnitType.DUT_MILLIMETERS`）的 C# 代码，用户粘贴到宏模块编译运行即可。详见 `references/revit-2016-automation.md`。 |
| **Dynamo for Revit** | `https://github.com/DynamoDS/DynamoRevit` | **仅历史版 1.3.4 / 2.0.3 兼容** | 从 GitHub Releases 或 `dynamobuilds.com` 寻找支持 Revit 2016 的历史安装包（1.3.4 最稳）。装好后 AI 可在 Dynamo 的 `Python Script` 节点（IronPython 2.7）里写代码驱动建模。 |
| **RevitPythonShell (RPS)** | `https://github.com/architecture-building-systems/revitpythonshell` | **仅历史 2016 分支/旧版 MSI 兼容**（新版仅支持 2018+） | 若需在 Revit 2016 内直接跑 IronPython 2.7 控制台，需在 GitHub 历史 Releases/Commits 中找 2016 版本安装包或使用 `.NET 4.5.2` 源码编译。 |
| **pyRevit** | `https://github.com/pyrevitlabs/pyRevit` | **官方已停止支持**（4.7+/5.x 仅支持 2019+；4.6.x 历史版有较多 UI/加载坑） | **不推荐**在 Revit 2016 强装新版 pyRevit；优先使用内置 C# 宏或 CAD 链接翻模流。 |
| **revit-mcp 类开源项目** | 各类 GitHub `revit-mcp` 仓库 | **不兼容**（普遍要求 Revit 2020~2026 / .NET 4.8 / .NET 8） | 切勿尝试强行编译挂接到 Revit 2016，直接走「方案 A（内置 C# 宏）+ 方案 B（Python DXF → AutoCAD 2018 DWG → Revit 2016 链接）」更稳更快。 |

---

## 六、参考的开源工程审图理念来源

本技能包中的 DRC 阻断门设计（零长线、重线、假标注拦截、比例一致性、多视口核对）参考并融合了开源社区中成熟 CAD Agent 工程规范思想（如 `AutoCAD-skills` 与 `draftseal` 的确定性审图契约），并全部落实为本地零联网、可重复执行的 `scripts/cad_bridge.py` 自动化校验工具。
