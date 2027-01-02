"""Apply configured title-block, note, and dimension checks."""
import re
from .models import Finding, TextInfo
from .ai.text_blocks import callout_blocks

_THREAD_CALLOUT = re.compile(
    r"\bM\d+(?:\.\d+)?(?:\s*[xX]\s*\d+(?:\.\d+)?)?\b|"
    r"\b(?:UNC|UNF|UNEF)\b|\bTAP(?:PED)?\b|\bTHREADED?\s+HOLE\b",
    re.IGNORECASE,
)
_THREAD_DESIGNATION = re.compile(
    r"\bM\d+(?:\.\d+)?(?:\s*[xX]\s*\d+(?:\.\d+)?)?\b|"
    r"\b(?:\d+\s*/\s*\d+|\d+(?:\.\d+)?)\s*-\s*\d+\s*(?:UNC|UNF|UNEF)\b",
    re.IGNORECASE,
)
_THREAD_MARKER = re.compile(r"\bTAP(?:PED)?\b|\bTHREADED?\s+HOLE\b", re.IGNORECASE)
_DEPTH = re.compile(r"\bDEEP|THRU|THROUGH|DEPTH\b|↧", re.IGNORECASE)
_COUNTERBORE = re.compile(
    r"\b(?:C\s*['’]?\s*BORE|COUNTER\s*BORE|CB)\b", re.IGNORECASE
)
_COUNTERSINK = re.compile(
    r"\b(?:CSK|C\s*['’]?\s*SINK|COUNTER\s*SINK)\b", re.IGNORECASE
)
_DIAMETER = re.compile(
    r"(?:Ø|ø|⌀|%%c|DIA\.?|φ)\s*(?:\d+(?:\.\d*)?|\.\d+)|"
    r"(?:\d+(?:\.\d*)?|\.\d+)\s*DIA\.?",
    re.IGNORECASE,
)


def _check_enabled(cfg, name):
    """Keep legacy configurations enabled unless a check is explicitly disabled."""
    return (cfg.get("phase1_checks") or {}).get(name, True)


def _callouts(data):
    """Include explicit CAD dimension text in the same local callout scan as notes."""
    texts = list(data.texts)
    for dimension in data.dims:
        text = dimension.text_override
        if not text or text.strip() in ("", "<>"):
            text = dimension.display_text
        if text:
            texts.append(TextInfo(text, dimension.pos or (0.0, 0.0)))
    return callout_blocks(texts, include_page=True)


def _has_diameter(flat):
    return bool(_DIAMETER.search(flat))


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

    units = (tb.get("units") or data.units or "").strip().lower()
    unit_aliases = {
        "millimeter": "mm",
        "millimeters": "mm",
        "millimetre": "mm",
        "millimetres": "mm",
        "inches": "inch",
    }
    units = unit_aliases.get(units, units)
    allowed_units = {
        str(unit).strip().lower()
        for unit in cfg.get("allowed_units", [])
        if str(unit).strip()
    }

    if not units or units == "unitless":
        out.append(Finding(
            "ERROR", "R002", "Units not specified",
            "Drawing units are missing or marked as unitless."
        ))
    elif units not in allowed_units:
        out.append(Finding(
            "ERROR", "R002", "Units outside company standard",
            f"Drawing units '{units}' are defined but are not in the approved list: "
            f"{', '.join(sorted(allowed_units))}."
        ))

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
    seen_callouts = set()
    callouts = _callouts(data)
    flattened_callouts = [" ".join(block.split()) for block, _, _ in callouts]
    has_counterbore_callout = any(
        _COUNTERBORE.search(block) and _has_diameter(block)
        for block in flattened_callouts
    )
    has_countersink_callout = any(
        _COUNTERSINK.search(block)
        and _has_diameter(block)
        and re.search(r"\d\s*(?:°|DEG(?:REES)?)|ANGLE", block, re.I)
        for block in flattened_callouts
    )
    has_thread_callout = any(
        _THREAD_DESIGNATION.search(block)
        for block in flattened_callouts
    )
    has_complete_thread_callout = any(
        _THREAD_DESIGNATION.search(block) and _DEPTH.search(block)
        for block in flattened_callouts
    )
    for block, pos, page_number in callouts:
        where = pos if data.source in ("dxf", "pdf") else None
        source_page = page_number if data.source == "pdf" else None
        flat = " ".join(block.split())
        normalized = flat.casefold()
        caption_only = not re.search(r"\d", flat)
        # External unified threads are a shaft length, not a hole depth.
        if (
            _check_enabled(cfg, "thread_depth")
            and _THREAD_CALLOUT.search(flat)
            and not (caption_only and has_complete_thread_callout)
            and not _DEPTH.search(flat)
            and not re.search(r"\b[123]A\b", flat, re.I)
            and ("R007", normalized) not in seen_callouts
        ):
            seen_callouts.add(("R007", normalized))
            out.append(Finding("WARNING", "R007", "Thread depth missing",
                               f"Thread callout '{flat}' has no depth or THRU indication.",
                               location=where, evidence=f"thread_callout={flat}",
                               page_number=source_page,
                               suggested_verification="Confirm the thread is a blind hole and specify its thread depth or THRU condition."))
        if (
            _check_enabled(cfg, "thread_specification")
            and _THREAD_MARKER.search(flat)
            and not (caption_only and has_thread_callout)
            and not _THREAD_DESIGNATION.search(flat)
            and ("R014", normalized) not in seen_callouts
        ):
            seen_callouts.add(("R014", normalized))
            out.append(Finding(
                "WARNING", "R014", "Thread designation missing",
                f"Threaded-hole callout '{flat}' does not state a supported thread designation.",
                location=where, evidence=f"thread_marker={_THREAD_MARKER.search(flat).group(0)}",
                page_number=source_page,
                suggested_verification="Specify the applicable thread standard and size, such as an M-series, UNC, UNF, or other drawing-standard designation.",
            ))
        if (
            _COUNTERBORE.search(flat)
            and _check_enabled(cfg, "counterbore_depth")
            and not (caption_only and has_counterbore_callout)
            and not _DEPTH.search(flat)
            and ("R009", normalized) not in seen_callouts
        ):
            seen_callouts.add(("R009", normalized))
            out.append(Finding("WARNING", "R009", "Counterbore depth missing",
                               f"Counterbore callout '{flat}' has no depth or THRU indication.",
                               location=where, evidence=f"counterbore_callout={flat}",
                               page_number=source_page,
                               suggested_verification="Specify counterbore depth or explicitly indicate a through feature."))
        if (
            _COUNTERBORE.search(flat)
            and _check_enabled(cfg, "counterbore_diameter")
            and not (caption_only and has_counterbore_callout)
            and not _has_diameter(flat)
            and ("R012", normalized) not in seen_callouts
        ):
            seen_callouts.add(("R012", normalized))
            out.append(Finding(
                "WARNING", "R012", "Counterbore diameter missing",
                f"Counterbore callout '{flat}' does not state an explicit counterbore diameter.",
                location=where, evidence=f"counterbore_callout={flat}",
                page_number=source_page,
                suggested_verification="Add or verify the counterbore diameter using the drawing's diameter notation.",
            ))
        if (
            _COUNTERSINK.search(flat)
            and _check_enabled(cfg, "countersink_angle")
            and not (caption_only and has_countersink_callout)
            and not re.search(r"\d\s*(?:°|DEG(?:REES)?)|ANGLE", flat, re.I)
            and ("R010", normalized) not in seen_callouts
        ):
            seen_callouts.add(("R010", normalized))
            out.append(Finding("WARNING", "R010", "Countersink angle missing",
                               f"Countersink callout '{flat}' has no angle.",
                               location=where, evidence=f"countersink_callout={flat}",
                               page_number=source_page,
                               suggested_verification="Specify the countersink included angle or verify the applicable standard callout."))
        if (
            _COUNTERSINK.search(flat)
            and _check_enabled(cfg, "countersink_diameter")
            and not (caption_only and has_countersink_callout)
            and not _has_diameter(flat)
            and ("R013", normalized) not in seen_callouts
        ):
            seen_callouts.add(("R013", normalized))
            out.append(Finding(
                "WARNING", "R013", "Countersink diameter missing",
                f"Countersink callout '{flat}' does not state an explicit countersink diameter.",
                location=where, evidence=f"countersink_callout={flat}",
                page_number=source_page,
                suggested_verification="Add or verify the countersink diameter using the drawing's diameter notation.",
            ))
    return out
