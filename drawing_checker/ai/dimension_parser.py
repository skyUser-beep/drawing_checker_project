"""Parse dimension candidates and units from extracted drawing text."""

import dataclasses
import math
import re

from ..models import DimensionPrediction

REVIEW_CONFIDENCE = 0.65
_VALUE = r"(?:\d+(?:\.\d*)?|\.\d+)"
_TOLERANCE = (
    rf"(?:(?:±|\+/-)\s*{_VALUE}|"
    rf"[+\-\u2212]\s*{_VALUE}(?:\s*(?:/\s*|\s+)[+\-\u2212]\s*{_VALUE})?)"
)
_DIMENSION = re.compile(
    rf"(?<![A-Za-z0-9.])"
    rf"(?P<marker>\u00C3\u02DC|Ø|ø|⌀|%%c|DIA\.?|φ|R|RAD\.?)?\s*"
    rf"(?P<value>{_VALUE})"
    rf"(?:\s*(?P<tolerance>{_TOLERANCE}))?"
    rf"\s*(?P<angle>°|DEG(?:REES)?)?"
    rf"\s*(?P<unit>mm|cm|in(?:ches?)?|\"|')?"
    rf"(?![A-Za-z0-9.]|/\s*{_VALUE})",
    re.IGNORECASE,
)
_NON_DIMENSION_LINE = re.compile(
    r"\b(?:DRG|DWG|DRAWING|PART|REV(?:ISION)?|MATERIAL|MATL|SCALE|"
    r"UNITS?|SURFACE|FINISH|UNF|UNC|THREAD)\b",
    re.IGNORECASE,
)
_GENERAL_TOLERANCE = re.compile(
    r"\b(?:GENERAL\s+)?TOLERANCE\b.*\bISO\b|(?:\.?X{2,3})\s*:",
    re.IGNORECASE,
)
_MILLIMETERS = re.compile(
    r"\b(?:UNITS?\s*[:=]?\s*|DIMENSIONS?\s+(?:ARE\s+)?(?:IN\s+)?)"
    r"(?:MILLIMETERS?|MILLIMETRES?|MM)\b",
    re.IGNORECASE,
)
_INCHES = re.compile(
    r"\b(?:UNITS?\s*[:=]?\s*|DIMENSIONS?\s+(?:ARE\s+)?(?:IN\s+)?)"
    r"(?:INCH(?:ES)?|IN)\b",
    re.IGNORECASE,
)
_COUNT_PREFIX = re.compile(r"(?P<count>\d+(?:\.\d+)?)\s*[xX]\s*$")
_TOLERANCE_ONLY_PREFIX = re.compile(r"\s*(?:±|\+/-|[+\-\u2212])\s*$")
_INCOMPLETE_TOLERANCE = re.compile(
    r"^\s*(?:(?:±|[+\-\u2212])\s*(?:/\s*[+\-\u2212]?)?|/\s*[+\-\u2212]?)\s*$"
)
_ZERO_PADDED_INTEGER = re.compile(r"0\d+")
_TOLERANCE_NOTE = re.compile(r"^\s*(?:GENERAL\s+)?TOLERANCES?\s*[:=]", re.IGNORECASE)
_ANGLE_TOLERANCE_NOTE = re.compile(
    r"^\s*ANGLES?\s*[:=]\s*(?:±|\+/-|[+\-\u2212])", re.IGNORECASE
)


def _parse_tolerance(tolerance_text):
    """Return the legacy magnitude and signed upper/lower deviations."""
    if not tolerance_text:
        return None, None, None
    symmetric = re.fullmatch(r"(?:±|\+/-)\s*(" + _VALUE + r")", tolerance_text.strip())
    if symmetric:
        magnitude = float(symmetric.group(1))
        return magnitude, magnitude, -magnitude

    deviations = re.findall(r"([+\-\u2212])\s*(" + _VALUE + r")", tolerance_text)
    if not deviations:
        return None, None, None
    upper = lower = None
    for sign, value in deviations:
        amount = float(value)
        if sign == "+":
            upper = amount
        else:
            lower = -amount
    return abs(float(deviations[0][1])), upper, lower


def _unit(value, default_unit):
    """Normalize common unit spellings while preserving an available default."""
    if not value:
        return default_unit
    normalized = value.lower()
    if normalized in ('"', "'", "in", "inch", "inches"):
        return "inch"
    return normalized


def infer_drawing_unit(texts, title_block=None):
    """Find a unit stated in the title block or drawing notes."""
    stated = (title_block or {}).get("units", "").strip()
    if stated:
        normalized = _unit(stated, None)
        if normalized in ("mm", "cm", "inch"):
            return normalized
    content = "\n".join(info.text for info in texts)
    if _MILLIMETERS.search(content):
        return "mm"
    if _INCHES.search(content):
        return "inch"
    return None


def parse_dimensions(texts, default_unit=None):
    """Parse dimension candidates while ignoring ordinary identifiers."""
    predictions = []
    for text_info in texts:
        text = text_info.text
        original_text = text_info.raw_text if text_info.raw_text is not None else text
        normalization_changed = original_text != text
        if (
            _NON_DIMENSION_LINE.search(text)
            or _GENERAL_TOLERANCE.search(text)
            or _TOLERANCE_NOTE.search(text)
            or _ANGLE_TOLERANCE_NOTE.search(text)
        ):
            continue
        for match in _DIMENSION.finditer(text):
            marker = (match.group("marker") or "").upper()
            angle = match.group("angle")
            unit_text = match.group("unit")
            tolerance_text = match.group("tolerance")
            prefix = text[:match.start()]
            suffix = text[match.end():]
            if _TOLERANCE_ONLY_PREFIX.fullmatch(prefix) or _INCOMPLETE_TOLERANCE.fullmatch(suffix):
                continue
            if _COUNT_PREFIX.search(prefix) and not marker and not unit_text and not angle:
                continue
            # A bare number is accepted only when the whole line is numeric;
            # this prevents revision codes and ordinary note text becoming dims.
            if not (marker or angle or unit_text or tolerance_text):
                if not re.fullmatch(r"[\s\d.,+-]+", text):
                    continue
            if marker.upper() in ("\u00C3\u02DC", "Ø", "⌀", "%%C", "DIA.", "DIA", "Φ"):
                dtype = "diameter"
            elif marker in ("R", "RAD.", "RAD"):
                dtype = "radius"
            elif angle:
                dtype = "angular"
            else:
                dtype = "linear"
            unit = "degrees" if dtype == "angular" else _unit(unit_text, default_unit)
            bbox = text_info.bbox
            location = (
                ((bbox[0] + bbox[2]) / 2, (bbox[1] + bbox[3]) / 2)
                if bbox
                else text_info.pos
            )
            # "6312-18" is a thread size or part code, not 6312 with a -18 tolerance. Real tolerances
            # carry a decimal point or a +/- sign.
            if (
                tolerance_text is not None
                and re.fullmatch(r"-\s*\d+", tolerance_text.strip())
                and "." not in match.group("value")
            ):
                continue
            tolerance, tolerance_upper, tolerance_lower = _parse_tolerance(tolerance_text)
            value = float(match.group("value"))
            if not math.isfinite(value) or any(
                item is not None and not math.isfinite(item)
                for item in (tolerance, tolerance_upper, tolerance_lower)
            ):
                continue
            count_match = _COUNT_PREFIX.search(prefix)
            quantity = None
            ambiguous_quantity = False
            if count_match and (marker or angle or unit_text or tolerance_text):
                count_value = float(count_match.group("count"))
                if math.isfinite(count_value) and count_value > 0 and count_value.is_integer():
                    quantity = int(count_value)
                else:
                    ambiguous_quantity = True
            ambiguous_zero_padding = (
                _ZERO_PADDED_INTEGER.fullmatch(match.group("value")) is not None
                and not (marker or angle or unit_text or tolerance_text)
            )
            compound_callout = bool(
                re.search(
                    r"\b(?:CSK|COUNTERSINK|COUNTER\s*SINK|"
                    r"CBORE|COUNTER\s*BORE|SFACE|SPOTFACE)\b",
                    original_text,
                    re.IGNORECASE,
                )
            )
            predictions.append(
                DimensionPrediction(
                    value=value,
                    unit=unit,
                    dtype=dtype,
                    raw_text=original_text,
                    confidence=text_info.confidence,
                    location=location,
                    bbox=bbox,
                    tolerance=tolerance,
                    value_text=match.group("value"),
                    tolerance_upper=tolerance_upper,
                    tolerance_lower=tolerance_lower,
                    needs_review=(
                        normalization_changed
                        or ambiguous_zero_padding
                        or ambiguous_quantity
                        or compound_callout
                    ),
                    quantity=quantity,
                    page_number=text_info.page_number,
                )
            )
    return _deduplicate_dimension_predictions(
        _flag_possible_diameter_misreads(predictions)
    )


def _deduplicate_dimension_predictions(predictions):
    """Remove duplicate OCR reads of the same dimension at the same image location.

    Identical values at different locations are retained because a drawing may
    legitimately repeat the same dimension on multiple views. When OCR produces
    overlapping boxes, keep the candidate with the highest confidence.
    """
    unique = []

    def _confidence(candidate):
        return candidate.confidence if candidate.confidence is not None else -1.0

    def _same_read(first, second):
        if (
            first.dtype != second.dtype
            or first.unit != second.unit
            or round(first.value, 6) != round(second.value, 6)
            or (
                round(first.tolerance, 6) if first.tolerance is not None else None
            ) != (
                round(second.tolerance, 6) if second.tolerance is not None else None
            )
            or first.tolerance_upper != second.tolerance_upper
            or first.tolerance_lower != second.tolerance_lower
            or first.quantity != second.quantity
        ):
            return False

        if first.bbox and second.bbox:
            ax0, ay0, ax1, ay1 = first.bbox
            bx0, by0, bx1, by1 = second.bbox
            intersection_width = max(0.0, min(ax1, bx1) - max(ax0, bx0))
            intersection_height = max(0.0, min(ay1, by1) - max(ay0, by0))
            intersection = intersection_width * intersection_height
            area_a = max(0.0, ax1 - ax0) * max(0.0, ay1 - ay0)
            area_b = max(0.0, bx1 - bx0) * max(0.0, by1 - by0)
            smaller_area = min(area_a, area_b)
            return smaller_area > 0 and intersection / smaller_area >= 0.70

        # Without OCR boxes, only merge virtually identical text positions.
        return (
            math.hypot(
                first.location[0] - second.location[0],
                first.location[1] - second.location[1],
            ) <= 2.0
        )

    for candidate in predictions:
        duplicate_index = next(
            (i for i, existing in enumerate(unique) if _same_read(existing, candidate)),
            None,
        )
        if duplicate_index is None:
            unique.append(candidate)
        elif _confidence(candidate) > _confidence(unique[duplicate_index]):
            unique[duplicate_index] = candidate

    return unique


_SINGLE_DIGIT_THREE_DECIMALS = re.compile(r"\d\.\d{3}")


def _flag_possible_diameter_misreads(predictions):
    """Send look-alike values to manual review when the drawing writes diameters as ``Ø.406``.

    OCR often reads the diameter symbol as a digit (``Ø.281`` -> ``6.281``). A bare single-digit,
    three-decimal value cannot be told apart from a real ``6.281`` by text alone. When the same
    drawing consistently writes diameters with a leading decimal point, such values are marked for
    manual review instead of being presented as confirmed candidates.
    """
    styled = sum(
        1 for p in predictions
        if p.dtype == "diameter" and (p.value_text or "").startswith(".")
    )
    if styled < 2:
        return predictions
    result = []
    for p in predictions:
        suspicious = (
            p.dtype == "linear"
            and _SINGLE_DIGIT_THREE_DECIMALS.fullmatch(p.value_text or "")
            and p.raw_text.strip() == p.value_text
        )
        result.append(dataclasses.replace(p, needs_review=True) if suspicious else p)
    return result
