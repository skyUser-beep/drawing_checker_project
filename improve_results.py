"""Reduce noise in image (OCR) reports. Run once from the project folder:  python improve_results.py"""
import shutil
from pathlib import Path

CLEANUP = '''"""Tidy OCR findings. Nothing is guessed or corrected; DXF and PDF results are untouched."""
import re

from .models import Finding


def tidy_image_findings(data, findings):
    if data.source != "image":
        return findings
    unclear = {f.issue_id.split("-")[-1] for f in findings if f.code == "AI003"}
    junk, kept = [], []
    for f in findings:
        if f.code in ("G017", "AI003"):
            continue
        if f.code == "AI001":
            number = f.issue_id.split("-")[-1]
            d = data.dimension_predictions[int(number) - 1]
            value, raw = (d.value_text or "").strip(), (d.raw_text or "").strip()
            if re.fullmatch(r"0\\d+", value) or re.fullmatch(r"\\d+\\s+\\d+", raw):
                junk.append(raw)
                continue
            if (d.unit == "inch" and re.fullmatch(r"\\d{3,}", value)
                    and d.tolerance_upper is not None and abs(d.tolerance_upper) < 0.05):
                f.title = "Possible lost decimal point"
                f.severity = "WARNING"
                f.message += f" Check whether the drawing shows .{value} instead of {value}."
            if number in unclear:
                f.message += " The feature it belongs to could not be identified."
        kept.append(f)
    if junk:
        kept.append(Finding(
            "SUGGESTION", "AI005", "Unreadable OCR fragments",
            "These look like broken text, not complete dimensions; check them on the drawing: "
            + "; ".join(repr(t) for t in dict.fromkeys(junk)),
            issue_id="AI005-0001"))
    return kept
'''

engine = Path("drawing_checker/engine.py")
if not engine.is_file():
    raise SystemExit("Run this from the drawing_checker_project folder.")
text = engine.read_text(encoding="utf-8")
anchor = "    from .ai.recommendation_engine import generate_recommendations\n"
if "tidy_image_findings" in text:
    raise SystemExit("Already applied.")
if anchor not in text:
    raise SystemExit("engine.py is different from expected; nothing changed. Send me engine.py.")
shutil.copy(engine, "engine.py.bak")
Path("drawing_checker/cleanup.py").write_text(CLEANUP, encoding="utf-8")
engine.write_text(text.replace(anchor,
    "    from .cleanup import tidy_image_findings\n"
    "    findings = tidy_image_findings(data, findings)\n" + anchor), encoding="utf-8")
print("Done. Backup: engine.py.bak. Restart the web app and check the drawing again.")