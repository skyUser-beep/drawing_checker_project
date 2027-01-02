"""Tidy OCR findings. Nothing is guessed or corrected; DXF and PDF results are untouched."""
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
            if re.fullmatch(r"0\d+", value) or re.fullmatch(r"\d+\s+\d+", raw):
                junk.append(raw)
                continue
            if (d.unit == "inch" and re.fullmatch(r"\d{3,}", value)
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
