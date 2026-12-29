// revit2016_smoke_cmd.cs — Pure C# 5 + Revit 2016 API (.NET 4.5.2) IExternalCommand reference template.
// Can be compiled offline via `scripts/revit2016_bridge.py compile-verify` or deployed as a one-click
// Revit 2016 External Tool via `scripts/revit2016_bridge.py install-addin` (zero Visual Studio needed).

using System;
using System.Collections.Generic;
using System.Linq;
using Autodesk.Revit.Attributes;
using Autodesk.Revit.DB;
using Autodesk.Revit.UI;

namespace CourseDesignAI
{
    [Transaction(TransactionMode.Manual)]
    public class SmokeGridCommand : IExternalCommand
    {
        private static double Mm(double mm)
        {
            return UnitUtils.ConvertToInternalUnits(mm, DisplayUnitType.DUT_MILLIMETERS);
        }

        public Result Execute(ExternalCommandData commandData, ref string message, ElementSet elements)
        {
            try
            {
                UIDocument uidoc = commandData.Application.ActiveUIDocument;
                if (uidoc == null)
                {
                    TaskDialog.Show("CourseDesignAI", "请先在 Revit 2016 中新建或打开一个项目文档。");
                    return Result.Cancelled;
                }

                Document doc = uidoc.Document;
                double[] xSpansMm = new double[] { 0.0, 6000.0, 12000.0 };
                string[] xNames = new string[] { "1", "2", "3" };
                double[] ySpansMm = new double[] { 0.0, 6000.0 };
                string[] yNames = new string[] { "A", "B" };
                double extMm = 1500.0;

                using (Transaction tx = new Transaction(doc, "CourseDesignAI Smoke Grid"))
                {
                    tx.Start();

                    double yMin = Mm(ySpansMm[0] - extMm);
                    double yMax = Mm(ySpansMm[ySpansMm.Length - 1] + extMm);
                    for (int i = 0; i < xSpansMm.Length; i++)
                    {
                        double x = Mm(xSpansMm[i]);
                        Line ln = Line.CreateBound(new XYZ(x, yMin, 0.0), new XYZ(x, yMax, 0.0));
                        Grid g = Grid.Create(doc, ln);
                        g.Name = xNames[i];
                    }

                    double xMin = Mm(xSpansMm[0] - extMm);
                    double xMax = Mm(xSpansMm[xSpansMm.Length - 1] + extMm);
                    for (int j = 0; j < ySpansMm.Length; j++)
                    {
                        double y = Mm(ySpansMm[j]);
                        Line ln = Line.CreateBound(new XYZ(xMin, y, 0.0), new XYZ(xMax, y, 0.0));
                        Grid g = Grid.Create(doc, ln);
                        g.Name = yNames[j];
                    }

                    tx.Commit();
                }

                TaskDialog.Show("CourseDesignAI", "Revit 2016 烟雾测试成功：已生成 3x2 标准轴网！");
                return Result.Succeeded;
            }
            catch (Exception ex)
            {
                message = ex.Message;
                return Result.Failed;
            }
        }
    }
}
