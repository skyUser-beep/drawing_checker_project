"""Fix the hole crash and three false findings (G001, G002, G003).
Run from the folder that contains drawing_checker.
"""
import shutil
from pathlib import Path

geometry = Path("drawing_checker/geometry.py")
holes = Path("drawing_checker/intelligence/hole_analyzer.py")
if not geometry.is_file() or not holes.is_file():
    raise SystemExit("Files not found. cd into the backend folder first.")

CHANGES = [
    (holes, "_nearest_neighbor_distances(circles)",
     "_nearest_neighbor_distances([c.center for c in circles])"),
    # "4X <>" still shows the measured value, so it is not an override.
    (geometry, "if d.text_override and d.measurement is not None:",
     'if d.text_override and "<>" not in d.text_override and d.measurement is not None:'),
    # One "4X" diameter callout covers four equal holes.
    (geometry, "    text_dias = _stated_diameters(data)\n",
     "    text_dias = list(_stated_diameters(data))\n"
     "    for d in data.dims:\n"
     '        count = re.match(r"\\s*(\\d+)\\s*[xX]", d.text_override or "")\n'
     '        if d.dtype == "diameter" and count and d.measurement is not None:\n'
     "            same = [c for c in data.circles if abs(c.diameter - d.measurement) <= tol]\n"
     "            if len(same) <= int(count[1]):\n"
     "                text_dias.append(d.measurement)\n"),
    # X and Y dimensions between the same points are not duplicates.
    (geometry, "            if points_match:\n                is_duplicate = True",
     "            gap = abs((d.angle or 0.0) - (previous.angle or 0.0)) % 180\n"
     "            if points_match and min(gap, 180 - gap) <= 0.5:\n"
     "                is_duplicate = True"),
]

texts = {p: p.read_text(encoding="utf-8") for p in (geometry, holes)}
skipped = []
for number, (path, old, new) in enumerate(CHANGES, 1):
    if new in texts[path] and old not in texts[path].replace(new, ""):
        continue
    if old in texts[path]:
        texts[path] = texts[path].replace(old, new)
    else:
        skipped.append(number)
for path, text in texts.items():
    if text != path.read_text(encoding="utf-8"):
        shutil.copy(path, path.name + ".hole.bak")
        path.write_text(text, encoding="utf-8")
print("Done. Restart the web app." + (f" Not applied (send me the files): {skipped}" if skipped else ""))