"""Apply configured title-block, note, and dimension checks."""
import re
from .models import Finding


def run_rules(data, cfg, category):
    """Check a drawing against the requirements for its category."""
    cat = cfg["categories"].get(category, cfg["categories"]["default"])
    out = []
    tb = data.title_block

    for field in cfg["required_title_block"]:
        if not tb.get(field):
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

    # Thread callouts need explicit depth information; this remains a warning
    # because thread semantics vary between drawing standards.
    for t in data.texts:
        if re.search(r"\bM\d+(\.\d+)?(x[\d.]+)?\b|UNC|UNF", t.text, re.I) and not re.search(
                r"DEEP|THRU|THROUGH|DEPTH|↧", t.text, re.I):
            out.append(Finding("WARNING", "R007", "Thread depth missing",
                               f"Thread '{t.text.strip()}' has no depth or THRU specified.",
                               location=t.pos if data.source == "dxf" else None))
    return out
