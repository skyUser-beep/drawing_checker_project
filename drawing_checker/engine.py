"""Route drawing inputs through the shared validation pipeline."""
import os
import yaml  # Reads the user-editable standards and threshold configuration.
from .extractor import extract
from .pdf_input import extract_pdf, extract_image, IMAGE_EXTS, OCRUnavailable
from .converters import dwg_to_dxf
from .rules import run_rules
from .geometry import run_geometry
from .history import HistoryDB, compare_history
from .models import Finding
from .ai.dimension_parser import REVIEW_CONFIDENCE

ORDER = {"ERROR": 0, "WARNING": 1, "SUGGESTION": 2}
SUPPORTED = (".dxf", ".dwg", ".pdf", ".jpg", ".jpeg", ".png") + IMAGE_EXTS


def load_config(path=None):
    """Load company drawing rules from YAML."""
    path = path or os.environ.get("DC_CONFIG") or os.path.join(
        os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "config", "standards.yaml")
    with open(path, encoding="utf-8") as f:
        return yaml.safe_load(f)


def load_drawing(path, cfg):
    """Load a supported drawing with its format-specific reader."""
    ext = os.path.splitext(path)[1].lower()
    if ext not in SUPPORTED:
        raise ValueError(f"Unsupported file type '{ext}'. Use {', '.join(SUPPORTED)}")
    if not os.path.isfile(path):
        raise FileNotFoundError(f"File not found: {path}")
    # Keep each format's parser isolated; DWG is converted to DXF before using
    # the existing CAD extraction path.
    if ext == ".pdf":
        return extract_pdf(path)
    if ext in (".jpg", ".jpeg", ".png"):
        return extract_image(path)
    if ext in IMAGE_EXTS:
        try:
            return extract_image(path)
        except OCRUnavailable as e:
            raise RuntimeError(str(e))
    if ext == ".dwg":
        dxf = dwg_to_dxf(path)
        data = extract(dxf, cfg["outline_layers"])
        data.path = path
        return data
    return extract(path, cfg["outline_layers"])


def verify(path, category="default", cfg=None, db_path=None, data=None):
    """Run drawing checks and return data, findings, and reference count."""
    cfg = cfg or load_config()
    data = data or load_drawing(path, cfg)
    # Run the long-standing deterministic checks first, then add only the
    # relevant CAD or raster evidence for this input source.
    # Determine whether a raster image has enough evidence
    # to be processed as an engineering drawing.
    validation_status = "not_checked"

    if data.source == "image":
        for note in data.notes:
            if note.startswith("Image validation:"):
                if "likely_drawing" in note:
                    validation_status = "likely_drawing"
                elif "needs_review" in note:
                    validation_status = "needs_review"
                elif "insufficient_evidence" in note:
                    validation_status = "insufficient_evidence"

    # Do not run engineering rules on unverified raster images.
    if data.source == "image" and validation_status != "likely_drawing":
        findings = [
            Finding(
                "WARNING",
                "IMG001",
                "Engineering drawing not confirmed",
                "The uploaded image has not been confirmed as an engineering drawing. "
                "Please review the image before engineering checks can be performed."
            )
        ]
    else:
        findings = run_rules(data, cfg, category)
    if data.source == "dxf":
        findings += run_geometry(data, cfg, category)
    for n in data.notes:
        if n.startswith(("PDF input", "Image input", "Scanned", "OCR")):
            findings.append(Finding("WARNING" if n.startswith("Scanned") else "SUGGESTION",
                                    "X001", "Input limitation", n))
    
    # Generate AI suggestions only for confirmed raster drawings.
    # Preserve existing behavior for non-image inputs.
    if data.source != "image" or validation_status == "likely_drawing":
        associated_dimensions = {
            association["dimension_index"]
            for association in data.dimension_associations
        }

        for index, dimension in enumerate(data.dimension_predictions, 1):
            low_confidence = (
                dimension.confidence is not None
                and dimension.confidence < REVIEW_CONFIDENCE
            )
            confidence_evidence = (
                f"confidence={dimension.confidence:.2f}"
                if dimension.confidence is not None else "confidence unavailable"
            )
            findings.append(Finding(
                "SUGGESTION",
                "AI001",
                "Dimension needs manual review" if low_confidence else "AI dimension candidate",
                f"OCR read '{dimension.raw_text}' as {dimension.value:g} "
                f"{dimension.unit or 'units'} ({dimension.dtype}); verify the text and its drawing context.",
                location=dimension.location,
                evidence=confidence_evidence,
                confidence=dimension.confidence,
                issue_id=f"AI001-{index:04d}",
                suggested_verification=(
                    "Zoom in on the highlighted text and compare it with the original drawing."
                ),
            ))
            if (
                data.source == "image"
                and index - 1 not in associated_dimensions
            ):
                findings.append(Finding(
                    "SUGGESTION",
                    "AI003",
                    "Dimension association unclear",
                    f"No nearby dimension line candidate was associated with '{dimension.raw_text}'. "
                    "The text may be a note or its dimension geometry may not have been detected.",
                    location=dimension.location,
                    issue_id=f"AI003-{index:04d}",
                    suggested_verification=(
                        "Confirm which feature this text dimensions; proximity matching is only a hint."
                    ),
                ))

        for index, symbol in enumerate(data.symbol_predictions, 1):
            findings.append(Finding(
                "SUGGESTION",
                "AI002",
                "Detected symbol candidate",
                f"The local model classified this region as '{symbol['class']}'; "
                "confirm the symbol and its engineering meaning.",
                location=tuple(symbol["location"]),
                evidence=f"confidence={symbol['confidence']:.2f}",
                confidence=symbol["confidence"],
                issue_id=f"AI002-{index:04d}",
                suggested_verification=(
                    "Compare the highlighted region with the source drawing; accept, reject, or mark corrected."
                ),
            ))

    n_refs = 0
    if db_path and data.source == "dxf":
        h, n_refs = compare_history(data, cfg, category, HistoryDB(db_path))
        findings += h
    findings.sort(key=lambda f: ORDER[f.severity])
    return data, findings, n_refs