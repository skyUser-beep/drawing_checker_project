using System;
using System.Diagnostics;
using System.IO;
using Autodesk.AutoCAD.ApplicationServices;
using Autodesk.AutoCAD.DatabaseServices;
using Autodesk.AutoCAD.EditorInput;
using Autodesk.AutoCAD.Runtime;

public class DrawingCheck
{
    // Set DC_PROJECT to the drawing_checker project folder.
    [CommandMethod("DCCHECK")]
    public void Run()
    {
        Document doc = Application.DocumentManager.MdiActiveDocument;
        Editor ed = doc.Editor;
        string project = Environment.GetEnvironmentVariable("DC_PROJECT");
        if (string.IsNullOrEmpty(project)) { ed.WriteMessage("\nSet DC_PROJECT first."); return; }

        var options = new PromptStringOptions("\nCategory [bracket/plate/shaft/gear/frame/default]: ")
            { DefaultValue = "default", UseDefaultValue = true };
        PromptResult answer = ed.GetString(options);
        if (answer.Status != PromptStatus.OK) return;
        string category = answer.StringResult.ToLowerInvariant();
        if (Array.IndexOf(new[] { "bracket", "plate", "shaft", "gear", "frame", "default" }, category) < 0)
        { ed.WriteMessage("\nUnknown category."); return; }

        try
        {
            string stem = Path.Combine(Path.GetTempPath(), "dc_" + Guid.NewGuid().ToString("N"));
            doc.Database.DxfOut(stem + ".dxf", 16, DwgVersion.AC1027); // copy; DWG unchanged
            var info = new ProcessStartInfo(Path.Combine(project, @"venv\Scripts\python.exe"),
                $"-m drawing_checker.send \"{stem}.dxf\" --category {category}")
                { WorkingDirectory = Path.Combine(project, "backend"), UseShellExecute = false, CreateNoWindow = true,
                  RedirectStandardError = true };
            info.EnvironmentVariables["PYTHONPATH"] = Path.Combine(project, "backend");
            using (Process p = Process.Start(info))
            {
                string error = p.StandardError.ReadToEnd();
                p.WaitForExit();
                if (p.ExitCode != 0) ed.WriteMessage("\nCheck failed: " + error);
            }
        }
        catch (System.Exception ex) { ed.WriteMessage("\nError: " + ex.Message); }
    }
}
