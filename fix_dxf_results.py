"""Remove false DXF warnings. Run from the folder that contains drawing_checker:
    ..\\venv\\Scripts\\python ..\\fix_dxf_results.py
"""
import re
import shutil
from pathlib import Path

extractor = Path("drawing_checker/extractor.py")
engine = Path("drawing_checker/engine.py")
if not extractor.is_file() or not engine.is_file():
    raise SystemExit("drawing_checker not found here. cd into the backend folder first.")
ex = extractor.read_text(encoding="utf-8")
en = engine.read_text(encoding="utf-8")

# 1. An outline whose last point repeats the first one is a closed outline.
if "closed = bool(e.closed)" not in ex:
    ex, a = re.subn(
        r'^( +)points = list\(e\.get_points\("xyb"\)\)\n',
        lambda m: m.group(0)
        + f"{m[1]}closed = bool(e.closed)\n"
        + f"{m[1]}if len(points) > 3 and max(abs(points[0][0] - points[-1][0]), abs(points[0][1] - points[-1][1])) <= 1e-6:\n"
        + f"{m[1]}    points, closed = points[:-1], True\n",
        ex, flags=re.M)
    ex, b = re.subn(r"closed=bool\(e\.closed\),(\s*bulges=\[\s*float\(p\[2\])", r"closed=closed,\1", ex)
    if not (a == 1 and b == 1):
        raise SystemExit("extractor.py is different from expected; nothing changed. Send me extractor.py.")

# 2. Title blocks and dimensions normally sit outside the outline.
anchor = "    from .ai.recommendation_engine import generate_recommendations\n"
if '("G018", "G021")' not in en:
    if anchor not in en:
        raise SystemExit("engine.py is different from expected; nothing changed. Send me engine.py.")
    en = en.replace(anchor, '    findings = [f for f in findings if f.code not in ("G018", "G021")]\n' + anchor)

for path, text in ((extractor, ex), (engine, en)):
    shutil.copy(path, f"{path.name}.dxf.bak")
    path.write_text(text, encoding="utf-8")
print("Done. Restart the web app and upload the DXF again.")
