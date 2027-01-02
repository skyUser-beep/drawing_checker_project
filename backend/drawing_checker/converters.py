"""Convert DWG files to DXF with the local ODA File Converter."""
import glob, os, shutil, subprocess, tempfile


class ConversionError(RuntimeError):
    """Raised when the external converter is unavailable or conversion fails."""

    pass


def find_oda():
    """Find ODA File Converter from its environment setting, PATH, or common folders."""
    env = os.environ.get("ODA_CONVERTER")
    if env and os.path.isfile(env):
        return env
    for name in ("ODAFileConverter", "ODAFileConverter.exe"):
        w = shutil.which(name)
        if w:
            return w
    patterns = [r"C:\Program Files\ODA\ODAFileConverter*\ODAFileConverter.exe",
                r"C:\Program Files (x86)\ODA\ODAFileConverter*\ODAFileConverter.exe",
                "/usr/bin/ODAFileConverter*", "/opt/ODAFileConverter*/ODAFileConverter"]
    for pat in patterns:
        hits = sorted(glob.glob(pat))
        if hits:
            return hits[-1]
    return None


def dwg_to_dxf(dwg_path, out_dir=None):
    """Convert one DWG file and return the resulting DXF path."""
    exe = find_oda()
    if not exe:
        raise ConversionError(
            "DWG input needs the ODA File Converter (free) to convert DWG -> DXF.\n"
            "Install it, or in AutoCAD use SAVEAS -> 'AutoCAD 2018 DXF', then check the .dxf file.")
    dwg_path = os.path.abspath(dwg_path)
    out_dir = out_dir or tempfile.mkdtemp(prefix="dc_dxf_")
    in_dir = tempfile.mkdtemp(prefix="dc_dwg_")
    shutil.copy2(dwg_path, in_dir)
    name = os.path.basename(dwg_path)
    # args: input_dir output_dir out_version out_type recurse audit filter
    # ODA accepts input/output directories and conversion settings as separate
    # arguments; using a copied input directory avoids mutating the source file.
    cmd = [exe, in_dir, out_dir, "ACAD2018", "DXF", "0", "1", name]
    try:
        subprocess.run(cmd, check=True, capture_output=True, timeout=180)
    except subprocess.SubprocessError as e:
        raise ConversionError(f"ODA File Converter failed: {e}")
    out = os.path.join(out_dir, os.path.splitext(name)[0] + ".dxf")
    if not os.path.isfile(out):
        raise ConversionError("Conversion finished but no DXF was produced.")
    return out
