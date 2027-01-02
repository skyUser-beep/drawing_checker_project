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
                $"-m drawing_checker check \"{stem}.dxf\" --category {category} --out \"{stem}.html\"")
                { WorkingDirectory = project, UseShellExecute = false, CreateNoWindow = true };
            using (Process p = Process.Start(info)) p.WaitForExit();
            if (File.Exists(stem + ".html"))
                Process.Start(new ProcessStartInfo(stem + ".html") { UseShellExecute = true });
            else ed.WriteMessage("\nCheck failed: no report was created.");
        }
        catch (System.Exception ex) { ed.WriteMessage("\nError: " + ex.Message); }
    }
}
