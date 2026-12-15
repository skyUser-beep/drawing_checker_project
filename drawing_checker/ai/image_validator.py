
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
}

DIMENSION_PATTERN = re.compile(
    r"\b\d+(?:\.\d+)?\s*(?:mm|cm|inch|in)\b|"
    r"(?:Ø|R)\s*\d+(?:\.\d+)?",
    re.IGNORECASE,
)


def _fallback_message(message):
    reason = classifier_unavailable_reason()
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


def validate_drawing_image(texts, geometry=None, image=None):
    """Classify an image with the local model or the existing evidence heuristic."""
    prediction = predict_image(image) if image is not None else None
    if prediction is not None:
        engineering_probability = prediction["engineering_probability"]
        if engineering_probability >= prediction["engineering_threshold"]:
            status = "likely_drawing"
            message = "The local classifier found strong engineering-drawing evidence."
        elif engineering_probability <= prediction["not_engineering_threshold"]:
            status = "not_engineering"
            message = "The local classifier found strong evidence that this is not an engineering drawing."
        else:
            status = "needs_review"
            message = "The local classifier is uncertain. Manual review is required."
        return (
            status,
            f"{message} Model version: {prediction['version']}.",
            engineering_probability,
        )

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
            _fallback_message(
                "Multiple independent technical drawing text indicators were detected."
            ),
            score,
        )

    if ocr_score >= 2 and geometry_score >= 1:
        return (
            "likely_drawing",
            _fallback_message(
                "Technical text and supporting geometric patterns were detected."
            ),
            score,
        )

    if ocr_score >= 1 or geometry_score >= 2:
        return (
            "needs_review",
            _fallback_message(
                "Some possible technical drawing evidence was detected. "
                "Manual review is required."
            ),
            score,
        )

    return (
        "insufficient_evidence",
        _fallback_message(
            "Not enough reliable evidence was detected to identify this image. "
            "This does not prove that the image is not an engineering drawing."
        ),
        score,
    )
