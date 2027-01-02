
"""Evaluate OCR and geometric evidence in raster images."""

import re

from .image_classifier import (
    classifier_unavailable_reason,
    initialize_image_classifier_safely,
    predict_image,
)

initialize_image_classifier_safely()


TECHNICAL_TERMS = {
    "drawing": "drawing",
    "drawing no": "drawing_number",
    "part no": "part_number",
    "material": "material",
    "scale": "scale",
    "tolerance": "tolerance",
    "projection": "projection",
    "revision": "revision",
    "dimension": "dimension",
    "diameter": "diameter",
    "radius": "radius",
    "section": "section",
    "detail": "detail",
    "surface finish": "surface_finish",
    "approved": "approval",
    "checked": "approval",
    "steel": "material_type",
    "aluminium": "material_type",
    # Drawing-specific vocabulary (plural forms, notes, hole callouts, unified threads).
    # Deliberately NOT generic words such as "thread" or "datum" that occur in ordinary text.
    "dimensions": "dimension",
    "tolerances": "tolerance",
    "unless otherwise specified": "general_note",
    "feature control frame": "gdt",
    "feature control frames": "gdt",
    "cbore": "hole_callout",
    "csk": "hole_callout",
    "sface": "hole_callout",
    "counterbore": "hole_callout",
    "countersink": "hole_callout",
    "spotface": "hole_callout",
    "unc": "thread_callout",
    "unf": "thread_callout",
}

DIMENSION_PATTERN = re.compile(
    r"\b\d+(?:\.\d+)?\s*(?:mm|cm|inch|in)\b|"
    r"(?:Ø|⌀|R)\s*(?:\d+(?:\.\d+)?|\.\d+)|"      # Ø20, R5, Ø.406
    r"\d*\.\d+\s*(?:±|\+/-)\s*\.?\d+",            # 1.750±.005, .500+/-.010
    re.IGNORECASE,
)


def _fallback_message(message):
    reason = (classifier_unavailable_reason() or "").rstrip(". ")
    return (
        f"Trained classifier unavailable: {reason}. "
        f"Using heuristic screening only. {message}"
    )


def classifier_fallback_notice(notes):
    marker = "Trained classifier unavailable:"
    for note in notes:
        if marker in note:
            reason = note.partition(marker)[2]
            reason = reason.partition(". Using heuristic screening only.")[0]
            return (
                f"Trained classifier unavailable: {reason.rstrip('. ')}. "
                "Using heuristic screening only."
            )
    return None


def _validate_drawing_evidence(texts, geometry):
    """Assess OCR and geometry without treating either as a standalone classifier."""
    geometry = geometry or {}

    recognized_text = " ".join(
        getattr(item, "text", str(item))
        for item in texts
    ).lower()

    recognized_text = re.sub(r"\s+", " ", recognized_text)

    matched_indicators = set()

    for term, category in TECHNICAL_TERMS.items():
        pattern = r"(?<!\w)" + re.escape(term) + r"(?!\w)"
        if re.search(pattern, recognized_text):
            matched_indicators.add(category)

    dimensions = DIMENSION_PATTERN.findall(recognized_text)

    # Geometry provides context, not proof.
    lines = len(geometry.get("lines", []))
    circles = len(geometry.get("circles", []))
    rectangles = len(geometry.get("rectangles", []))
    parallel_pairs = len(geometry.get("parallel_line_pairs", []))
    perpendicular_pairs = len(geometry.get("perpendicular_line_pairs", []))
    repeated_circles = len(geometry.get("repeated_circle_groups", []))

    ocr_score = len(matched_indicators) + (1 if dimensions else 0)

    geometry_score = sum([
        lines >= 20,
        rectangles >= 2,
        parallel_pairs >= 5,
        perpendicular_pairs >= 5,
        repeated_circles >= 1,
    ])

    score = ocr_score + geometry_score

    if ocr_score >= 4 and dimensions:
        return (
            "likely_drawing",
            "Multiple technical text indicators were detected.",
            score,
        )

    if ocr_score >= 2 and geometry_score >= 1:
        return (
            "likely_drawing",
            "Technical text and supporting geometry were detected.",
            score,
        )

    if ocr_score >= 1 or geometry_score >= 2:
        return (
            "needs_review",
            "Some possible technical drawing evidence was detected; manual review is required.",
            score,
        )

    return (
        "insufficient_evidence",
        "Not enough reliable evidence was detected; this does not prove the image "
        "is not a drawing.",
        score,
    )


def validate_drawing_image(texts, geometry=None, image=None):
    """Combine the local image classifier with independent OCR/geometry evidence."""
    prediction = predict_image(image) if image is not None else None
    status, evidence_message, evidence_score = _validate_drawing_evidence(
        texts, geometry
    )
    if prediction is not None:
        engineering_probability = prediction["engineering_probability"]
        if engineering_probability >= prediction["engineering_threshold"]:
            return (
                "likely_drawing",
                "The local classifier found strong engineering-drawing evidence. "
                f"Model version: {prediction['version']}.",
                engineering_probability,
            )
        if engineering_probability <= prediction["not_engineering_threshold"]:
            return (
                "not_engineering",
                "The local classifier found strong evidence that this is not an "
                "engineering drawing. "
                f"Model version: {prediction['version']}.",
                engineering_probability,
            )
        if status == "likely_drawing":
            return (
                "likely_drawing",
                "The classifier is uncertain, but independent OCR and geometry evidence "
                f"supports a drawing. {evidence_message} Model version: {prediction['version']}.",
                engineering_probability,
            )
        return (
            "needs_review",
            "The local classifier is uncertain. "
            f"{evidence_message} Manual review is required. Model version: {prediction['version']}.",
            engineering_probability,
        )

    return (
        status,
        _fallback_message(evidence_message),
        evidence_score,
    )
