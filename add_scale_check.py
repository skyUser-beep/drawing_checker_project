"""Add the DIMLFAC warning (D900). Run from the folder that contains drawing_checker:
    ..\\venv\\Scripts\\python ..\\add_scale_check.py
"""
import shutil
from pathlib import Path

CHECK = '''"""Warn when a DXF dimension style scales the displayed value (DIMLFAC)."""
import ezdxf

from .models import Finding


def check_dimension_scale(path):
    if not str(path).lower().endswith(".dxf"):
        return []
    try:
        doc = ezdxf.readfile(str(path))
    except Exception:
        return []  # the main extractor reports unreadable files
    scaled = {}
    for layout in doc.layouts:
        for dim in layout.query("DIMENSION"):
            # Angles are not scaled; typed text replaces the measured value.
            if dim.dimtype in (2, 5) or dim.dxf.get("text", "") not in ("", "<>"):
                continue
            factor = dim.override().get("dimlfac", 1.0)
            # Negative factors do not apply in model space.
            if layout.name == "Model" and factor < 0:
                continue
            factor = abs(factor)
            if factor and abs(factor - 1.0) > 1e-9:
                scaled[factor] = scaled.get(factor, 0) + 1
    return [Finding(
        "WARNING", "D900", "Dimension values are scaled",
        f"{count} dimension(s) display {factor:g} times the drawn length (DIMLFAC={factor:g}). "
        "Confirm this is intended, for example a scaled detail view or a unit conversion.",
        issue_id=f"D900-{number:04d}",
    ) for number, (factor, count) in enumerate(scaled.items(), 1)]
'''

engine = Path("drawing_checker/engine.py")
if not engine.is_file():
    raise SystemExit("drawing_checker not found here. cd into the backend folder first.")
text = engine.read_text(encoding="utf-8")
anchor = "    from .ai.recommendation_engine import generate_recommendations\n"
if "check_dimension_scale" in text:
    raise SystemExit("Already applied.")
if anchor not in text or "def verify(\n    path" not in text.replace("def verify(path", "def verify(\n    path"):
    raise SystemExit("engine.py is different from expected; nothing changed. Send me engine.py.")
shutil.copy(engine, "engine.py.scale.bak")
Path("drawing_checker/scale_check.py").write_text(CHECK, encoding="utf-8")
engine.write_text(text.replace(anchor,
    "    from .scale_check import check_dimension_scale\n"
    "    findings.extend(check_dimension_scale(path))\n" + anchor), encoding="utf-8")
print("Done. Restart the web app and upload the DXF again.")