# Revit 2016–2020 参数化建模与 CAD 联动实战指南

本指南覆盖 **Autodesk Revit 2016–2020（.NET Framework 4.x / C# 5 / `DisplayUnitType` 旧单位 API）**，核心原则是**诚实避坑、零闪退、一次跑通**。
> 实测状态：Revit `2016` 已完成离线编译 + 挂载 + 启动建模全链路实测；Revit `2020` 已通过真实 `RevitAPI.dll` 离线烟雾与全 API 切面编译（0 错误）。Revit `2021+`（`ForgeTypeId` / `Floor.Create` / `.NET 8`）暂不在本指南适配范围内。

---

## 一、Revit 2016 核心版本红线（AI 写代码前必读）

Revit 在 2021/2022 之后经历了大规模 API 破坏性更新。AI 给 **Revit 2016** 写 C# 宏或 IronPython 脚本时，必须严守以下 6 条兼容铁律，否则必然编译报错：

1. **单位换算必须用 `DisplayUnitType`，严禁使用 `ForgeTypeId` / `UnitTypeId`**
   - Revit 内部长度单位永远是**英尺（feet）**，1 ft = `304.8 mm`。
   - **Revit 2016 正确写法**：
     ```csharp
     double MmToFt(double mm)
     {
         return UnitUtils.ConvertToInternalUnits(mm, DisplayUnitType.DUT_MILLIMETERS);
     }
     // 或直接：double MmToFt(double mm) { return mm / 304.8; }
     ```
   - **禁止写法**（2021+ 才存在，2016 必报错）：`UnitTypeId.Millimeters`、`ForgeTypeId`、`SpecTypeId`。
2. **创建轴网与标高用 `doc.Create.NewGrid` / `doc.Create.NewLevel`（而非 2019+ 静态方法）**
   - 轴网：`Grid.Create(doc, Line.CreateBound(p1, p2))` 在 2016 可用；标高在 2016 推荐 `Level.Create(doc, elevFt)`（Revit 2016 起引入，或兼容 `doc.Create.NewLevel(elevFt)`）。
3. **创建楼板（Floor）用 `doc.Create.NewFloor(...)`，严禁使用 2022+ 的 `Floor.Create(...)`**
   - Revit 2016 正确签名：`doc.Create.NewFloor(CurveArray profile, FloorType floorType, Level level, bool structural)`。
4. **所有修改模型的操作必须包裹在 `Transaction` 中**
   - 每个 `using (Transaction tx = new Transaction(doc, "操作名")) { tx.Start(); ... tx.Commit(); }` 必须有明确的 `Start()` 和 `Commit()`。
5. **放置柱、梁前必须先激活族类型（`FamilySymbol.Activate()`）**
   - 如果 `FamilySymbol` 从未在当前项目中使用过，不先调用 `if (!symbol.IsActive) { symbol.Activate(); doc.Regenerate(); }` 直接放置会抛出异常！
6. **语言与运行时限制**
   - Revit 2016 对应 **.NET Framework 4.5.2**、C# 5/6 语法（**不要用 C# 8+ 的 `switch` 表达式、目标类型 `new()`、范围运算符 `^1`、文件范围命名空间 `namespace X;` 等新语法！**）。

---

## 二、实战路线（按推荐优先级）

### 路线 0（零 VS 最推荐）：离线真编译校验 + 一键外部工具挂载（`scripts/revit2016_bridge.py`）

利用 Windows 系统自带的 `.NET Framework 4 / C# 5` 官方编译器（`csc.exe`，无需安装 Visual Studio）直接链接本机 `RevitAPI.dll` 与 `RevitAPIUI.dll`：

```powershell
# 1. 环境体检（定位 csc.exe + 本机 RevitAPI.dll / RevitAPIUI.dll + Addins\2016）
python .\scripts\revit2016_bridge.py check

# 2. 烟雾编译自检（编译 examples/revit2016_smoke_cmd.cs）
python .\scripts\revit2016_bridge.py smoke-test

# 3. 编译校验 AI 生成的任意 Revit 2016 C# 脚本（保证 0 语法/API 错误）
python .\scripts\revit2016_bridge.py compile-verify --cs .\work\build_model.cs

# 4. 一键编译并挂载到 Revit 2016「附加模块 -> 外部工具」（免宏管理器粘贴）
python .\scripts\revit2016_bridge.py install-addin --cs .\work\build_model.cs --name "一键建模"

# 5. 卸载清理
python .\scripts\revit2016_bridge.py uninstall-addin
```

> **C# 5 语法铁律（`csc.exe` 强制要求）**：使用 `string.Format(...)` 替代 `$""`；使用 `{ return ...; }` 替代 `=>` 表达式成员；使用显式 `if (x != null)` 替代 `?.`；单位换算使用 `DisplayUnitType.DUT_MILLIMETERS`。

### 路线 A（强烈首选，零外部插件）：Revit 2016 内置 SharpDevelop C# 宏

**优点**：不需要装任何第三方插件，不挑系统环境，直接读取本技能包的 `spec.json` 参数批量建标高、轴网、结构柱、框架梁、楼板与墙体。

#### 操作步骤（给用户的 4 步指引）：
1. 打开 Revit 2016，新建建筑或结构样板项目（推荐选 `StructuralAnalysis-DefaultCHSCHS.rte` 或学校提供的 `.rte` 样板）。
2. 顶部菜单点击 **「管理（Manage）」→「宏管理器（Macro Manager）」**。
3. 切换到「文档（Document）」标签页 → 点击「创建 → 模块（Module）」→ 名称填 `CourseDesign`，语言选 **C#** → Revit 会自动打开内置 SharpDevelop 编辑器。
4. 在模块里新建一个宏（如 `BuildFromSpec`），将 AI 生成的 C# 代码粘贴覆盖宏方法体 → 按 `F8` 生成（Build）→ 回到 Revit 宏管理器选中 `BuildFromSpec` 点 **「运行（Run）」**。

#### Revit 2016 零踩坑 C# 宏标准骨架（AI 可直接基于此扩展）

```csharp
using System;
using System.Collections.Generic;
using System.Linq;
using Autodesk.Revit.DB;
using Autodesk.Revit.DB.Structure;
using Autodesk.Revit.UI;

namespace CourseDesign
{
    [Autodesk.Revit.Attributes.Transaction(Autodesk.Revit.Attributes.TransactionMode.Manual)]
    [Autodesk.Revit.DB.Macros.AddInId("A1B2C3D4-E5F6-4789-9012-3456789ABCDE")]
    public partial class ThisDocument
    {
        private static double Mm(double mm)
        {
            return UnitUtils.ConvertToInternalUnits(mm, DisplayUnitType.DUT_MILLIMETERS);
        }

        public void BuildGridAndStructure()
        {
            Document doc = this.Document;

            // 示例参数（实际使用时由 AI 根据 spec.json 生成常量数组或直接解析简易文本/CSV）
            double[] xSpansMm = new double[] { 0, 6000, 12000, 18000 };
            string[] xNames   = new string[] { "1", "2", "3", "4" };
            double[] ySpansMm = new double[] { 0, 6000, 12000 };
            string[] yNames   = new string[] { "A", "B", "C" };
            double extendMm   = 1500.0;

            using (Transaction tx = new Transaction(doc, "Generate Grids and Columns"))
            {
                tx.Start();

                // 1. 生成竖向轴网（1, 2, 3, 4）
                double yMin = Mm(ySpansMm[0] - extendMm);
                double yMax = Mm(ySpansMm[ySpansMm.Length - 1] + extendMm);
                for (int i = 0; i < xSpansMm.Length; i++)
                {
                    double x = Mm(xSpansMm[i]);
                    Line line = Line.CreateBound(new XYZ(x, yMin, 0), new XYZ(x, yMax, 0));
                    Grid g = Grid.Create(doc, line);
                    g.Name = xNames[i];
                }

                // 2. 生成横向轴网（A, B, C）
                double xMin = Mm(xSpansMm[0] - extendMm);
                double xMax = Mm(xSpansMm[xSpansMm.Length - 1] + extendMm);
                for (int j = 0; j < ySpansMm.Length; j++)
                {
                    double y = Mm(ySpansMm[j]);
                    Line line = Line.CreateBound(new XYZ(xMin, y, 0), new XYZ(xMax, y, 0));
                    Grid g = Grid.Create(doc, line);
                    g.Name = yNames[j];
                }

                // 3. 获取最低标高与第一个已载入的结构柱族类型（按名称模糊匹配或取首个）
                Level baseLevel = new FilteredElementCollector(doc)
                    .OfClass(typeof(Level))
                    .Cast<Level>()
                    .OrderBy(l => l.Elevation)
                    .FirstOrDefault();

                FamilySymbol colSymbol = new FilteredElementCollector(doc)
                    .OfCategory(BuiltInCategory.OST_StructuralColumns)
                    .OfClass(typeof(FamilySymbol))
                    .Cast<FamilySymbol>()
                    .FirstOrDefault();

                if (baseLevel != null && colSymbol != null)
                {
                    if (!colSymbol.IsActive)
                    {
                        colSymbol.Activate();
                        doc.Regenerate();
                    }
                    foreach (double xm in xSpansMm)
                    {
                        foreach (double ym in ySpansMm)
                        {
                            XYZ pt = new XYZ(Mm(xm), Mm(ym), baseLevel.Elevation);
                            doc.Create.NewFamilyInstance(pt, colSymbol, baseLevel, StructuralType.Column);
                        }
                    }
                }

                tx.Commit();
            }

            TaskDialog.Show("Done", "轴网与结构柱已按 spec 参数生成完成！");
        }
    }
}
```

> **提示**：为了避免 Revit 2016 的 SharpDevelop 缺少 `Newtonsoft.Json` 引用报错，**最稳的方式**是让 AI 用 Python 读取 `spec.json` 后，直接把坐标和构件表渲染成上述 C# 宏源代码文件（`.cs`）中的原生数组/结构体，用户只需复制粘贴一次，**零第三方 DLL 依赖**！

---

### 路线 B（最省心混合流）：Python (`ezdxf`) → AutoCAD 2018 → Revit 2016 双向联动

特别适合需要同时交 **Revit 三维模型** 和 **国标 2D 施工图（CAD `.dwg`）** 的课程设计：

1. **正向下发底图（CAD → Revit 2016）**：
   - AI 用 Python `ezdxf` 按 `spec.json` 精确生成 1:1 毫米制分层 `.dxf`（清晰拆分图层：`REVIT_轴网`、`REVIT_柱`、`REVIT_梁`、`REVIT_墙`、`REVIT_板边`），经 `cad_bridge.py convert --version 2013`（或 `2018`；注：**Revit 2016 链接 DWG 时，务必用 `--version 2013` 转成 AutoCAD 2013 DWG 格式！**因为 Revit 2016 发布早于 AutoCAD 2018，直接读 R2018 DWG 会提示版本过高无法导入！）。
   - **这条避坑超级关键**：
     > **发给 Revit 2016 导入/链接的 `.dwg` 文件，必须使用 `cad_bridge.py convert --version 2013`（或直接用 R2010/R2013 `.dxf`）！**
   - 用户在 Revit 2016 中点「插入 → 链接 CAD」，导入单位选**毫米**、定位选**自动 - 原点到原点**，即可精准拾取线翻模或核对定位。

2. **反向规范出图（Revit 2016 → AutoCAD 2018）**：
   - 在 Revit 2016 切好平面/立面/剖面视图，导出为 `.dwg`。
   - 用本技能包 `cad_bridge.py inspect` 检查文字乱码、重线、比例与图框，再通过 Python + AutoCAD 2018 `accoreconsole.exe` 批量套用国标图框、统一图层线宽与打印标准矢量 PDF。

---

### 路线 C（可选历史插件）：Dynamo 1.3.4 / RevitPythonShell (2016)

如果用户希望在 Revit 2016 里反复调参，可选择装配以下历史兼容版本：
1. **Dynamo for Revit 1.3.4**（或 2.0.3）：
   - 来源：`https://github.com/DynamoDS/DynamoRevit/releases` 或历史安装包归档。
   - 装配后，在 Dynamo 中拖入一个 `Python Script` 节点（IronPython 2.7），AI 编写标准 Revit 2016 Python 节点代码（同样遵守 `DisplayUnitType.DUT_MILLIMETERS` 与 `TransactionManager.Instance.EnsureInTransaction(doc)`），即可在界面内实时驱动模型。
2. **RevitPythonShell (2016 历史版)**：
   - 来源：`https://github.com/architecture-building-systems/revitpythonshell`（需查找针对 Revit 2016 的历史 Release/Tag）。
   - 装好后可通过内置控制台直接加载并运行 `.py` 脚本。
3. **再次提醒**：不要给 Revit 2016 安装新版 `pyRevit (v4.7+/v5.x)` 或 `revit-mcp`，会因为 `.NET Framework 4.5.2` 与 API 不兼容直接加载失败。

---

## 四、Revit 2016 实战踩坑速查（真实项目实测）

1. **`RoomTagType` 不能直接传入 `FilteredElementCollector.OfClass()`**
   - 直接写 `.OfClass(typeof(RoomTagType))` 会抛出 `ArgumentException`。
   - **正确写法**：先用 `.OfCategory(BuiltInCategory.OST_RoomTags).OfClass(typeof(FamilySymbol))` 收集，再 `.Cast<RoomTagType>()`（或按类型过滤转换）。
2. **`IFailuresPreprocessor` 签名（防止 `CS0266` / `CS1502` / `CS1503`）**
   - `failuresAccessor.GetFailureMessages()` 返回的是 **`IList<FailureMessageAccessor>`**（不是 `IList<FailureMessage>`），调用 `failuresAccessor.DeleteWarning(w)` 自动清除可忽略警告（如门窗洞口与连接墙冲突提示），避免弹窗阻塞无人值守执行。
3. **视图比例参数在 Revit 2016 为只读**
   - `plan.get_Parameter(BuiltInParameter.VIEW_SCALE).Set(50)` 会报只读错误。
   - **正确写法**：直接赋值 **`plan.Scale = 50;`**。
4. **窗台高度参数枚举名（防止 `CS0117`）**
   - 正确枚举是 **`BuiltInParameter.INSTANCE_SILL_HEIGHT_PARAM`**，而非 `INSTANCE_SILL_HEIGHT`。
5. **事务边界与 `ExportImage` 输出文件名**
   - 所有创建元素、`doc.Regenerate()` 操作必须放在 `Transaction.Start()` 与 `Commit()` 之间。
   - Revit 2016 `ExportImage` 会自动拼接视图类型前缀（如 ` - 楼层平面 - 一层平面图.png`），脚本定位导出 PNG 时应按时间/最新文件轮询重命名，不要硬编码 `view.Name + ".png"`。
6. **`.addin` 按钮中文名乱码防护**
   - 部分中文版 Revit 2016 读取无 BOM 的 UTF-8 `.addin` 文件时会按 GBK 解码导致外部工具菜单乱码；`revit2016_bridge.py` 现已改用 `utf-8-sig`（UTF-8 BOM）写出，并建议优先使用简洁的 ASCII `--name` 以获最佳兼容性。
