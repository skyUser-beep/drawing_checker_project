"""Apply configured title-block, note, and dimension checks."""
import re
from .models import Finding
from .ai.text_blocks import callout_blocks


def run_rules(data, cfg, category):
    """Check a drawing against the requirements for its category."""
    cat = cfg["categories"].get(category, cfg["categories"]["default"])
    out = []
    tb = data.title_block

    required = cfg["required_title_block"]
    missing = [field for field in required if not tb.get(field)]
    if data.source in ("image", "pdf") and len(missing) == len(required):
        # Nothing at all was read from the title block. Four identical errors would be noise: a detail
        # view or figure may have no title block, and a poor scan may simply not be readable.
        out.append(Finding("WARNING", "R011", "No title block detected",
                           f"None of the title-block fields ({', '.join(required)}) could be read. If this "
                           "drawing has a title block, rescan at 300 DPI or more; if it is a detail view, "
                           "mark this finding not applicable."))
    else:
        for field in missing:
            out.append(Finding("ERROR", "R001", f"{field.replace('_', ' ').title()} not specified",
                               f"Title block field '{field}' is missing or empty."))

    units = (tb.get("units") or data.units or "").lower()
    if not any(u in units for u in cfg["allowed_units"]):
        out.append(Finding("ERROR", "R002", "Units not specified",
                           "Drawing units (mm/inch) are not clearly specified."))

    text = data.all_text
    has_general = bool(re.search(cfg["general_tolerance_regex"], text, re.I))
    has_individual = any(d.has_tolerance for d in data.dims)
    if cat.get("require_general_tolerance") and not (has_general or has_individual):
        out.append(Finding("WARNING", "R003", "Tolerance information incomplete",
                           "No general tolerance note (e.g. ISO 2768-m) and no individual dimension tolerances were found."))
    if cat.get("require_surface_finish") and not re.search(cfg["surface_finish_regex"], text, re.I):
        out.append(Finding("WARNING", "R004", "Surface finish not specified",
                           f"Surface finish is required for the '{category}' category."))
    if cat.get("require_heat_treatment") and not re.search(cfg["heat_treatment_regex"], text, re.I):
        out.append(Finding("WARNING", "R005", "Heat treatment not specified",
                           f"A heat treatment note is required for the '{category}' category."))
    if data.source == "dxf" and not data.dims:
        out.append(Finding("ERROR", "R006", "No dimensions found",
                           "The drawing contains no DIMENSION entities."))
    if cat.get("require_gdt") and data.source == "dxf" and data.fcf_count == 0 and not re.search(
            r"[⌖⏤⟂∥◎⌓⌒↗]", text):
        out.append(Finding("WARNING", "R008", "No geometric tolerances (GD&T)",
                           f"No feature control frames found; GD&T is expected for the '{category}' category."))

    # Callouts are read as whole blocks because OCR splits one note over several lines.
    depth_words = r"DEEP|THRU|THROUGH|DEPTH|↧"
    for block, pos in callout_blocks(data.texts):
        where = pos if data.source == "dxf" else None
        flat = " ".join(block.split())
        # Thread callouts need explicit depth information; this remains a warning because
        # thread semantics vary between drawing standards. External unified threads (class
        # 1A/2A/3A, e.g. 1.125-12 UNF-2A) are a length on the shaft, not a hole depth.
        if re.search(r"\bM\d+(\.\d+)?(x[\d.]+)?\b|UNC|UNF", flat, re.I) and not re.search(
                depth_words, flat, re.I) and not re.search(r"\b[123]A\b", flat):
            out.append(Finding("WARNING", "R007", "Thread depth missing",
                               f"Thread '{flat}' has no depth or THRU specified.", location=where))
        has_number = re.search(r"\d", flat)
        if has_number and re.search(r"\bC\s?BORE\b|\bCOUNTER\s?BORE\b", flat, re.I) and not re.search(
                depth_words, flat, re.I):
            out.append(Finding("WARNING", "R009", "Counterbore depth missing",
                               f"Counterbore callout '{flat}' has no depth.", location=where))
        if has_number and re.search(r"\bCSK\b|\bC\s?SINK\b|\bCOUNTER\s?SINK\b", flat, re.I) and not re.search(
                r"\d\s*(?:°|DEG)|ANGLE", flat, re.I):
            out.append(Finding("WARNING", "R010", "Countersink angle missing",
                               f"Countersink callout '{flat}' has no angle.", location=where))
    return out
