"""Route drawing inputs through the shared validation pipeline."""
import os
import re
import yaml  # Reads the user-editable standards and threshold configuration.
from .extractor import extract
from .pdf_input import extract_pdf, extract_image, IMAGE_EXTS, OCRUnavailable
from .converters import dwg_to_dxf
from .rules import run_rules
from .dimension_checks import run_dimension_checks
from .tolerance_checks import run_tolerance_checks
from .note_checks import run_note_checks
from .revision import compare_revisions, resolve_previous, revision_features
from .geometry import run_geometry
from .check_outcomes import record_check_group, record_check_outcome
from .history import HistoryDB, compare_history
from .models import Finding
from .ai.dimension_association import MIN_ASSOCIATION_CONFIDENCE
from .ai.dimension_parser import REVIEW_CONFIDENCE
from .ai.image_validator import classifier_fallback_notice
from .intelligence import (
    run_dimension_intelligence,
    run_hole_pattern_intelligence,
    run_tolerance_intelligence,
)

ORDER = {"ERROR": 0, "WARNING": 1, "SUGGESTION": 2}
SUPPORTED = (".dxf", ".dwg", ".pdf", ".jpg", ".jpeg", ".png") + IMAGE_EXTS


def load_config(path=None):
    """Load company drawing rules from YAML."""
    path = path or os.environ.get("DC_CONFIG") or os.path.join(
        os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "config", "standards.yaml")
    with open(path, encoding="utf-8") as f:
        return yaml.safe_load(f)


def load_drawing(path, cfg, image_kind="drawing", confirmed_by=None):
    """Load a supported drawing with its format-specific reader."""
    ext = os.path.splitext(path)[1].lower()
    if ext not in SUPPORTED:
        raise ValueError(f"Unsupported file type '{ext}'. Use {', '.join(SUPPORTED)}")
    if not os.path.isfile(path):
        raise FileNotFoundError(f"File not found: {path}")
    if image_kind not in ("drawing", "cad_inspection"):
        raise ValueError(f"Unsupported image kind '{image_kind}'.")
    if image_kind == "cad_inspection" and ext not in IMAGE_EXTS:
        raise ValueError("CAD inspection workflow is only available for raster images.")
    # Keep each format's parser isolated; DWG is converted to DXF before using
    # the existing CAD extraction path.
    if ext == ".pdf":
        return extract_pdf(path)
    if ext in (".jpg", ".jpeg", ".png"):
        return extract_image(path, image_kind=image_kind, confirmed_by=confirmed_by)
    if ext in IMAGE_EXTS:
        try:
            return extract_image(path, image_kind=image_kind, confirmed_by=confirmed_by)
        except OCRUnavailable as e:
            raise RuntimeError(str(e))
    if ext == ".dwg":
        dxf = dwg_to_dxf(path)
        data = extract(dxf, cfg["outline_layers"])
        data.path = path
        return data
    return extract(path, cfg["outline_layers"])


def verify(
    path,
    category="default",
    cfg=None,
    db_path=None,
    data=None,
    image_kind="drawing",
    confirmed_by=None,
    previous=None,
):
    """Run drawing checks and return data, findings, and reference count."""
    cfg = cfg or load_config()
    data = data or load_drawing(path, cfg, image_kind=image_kind, confirmed_by=confirmed_by)
    if data.source == "image" and data.image_kind == "cad_inspection":
        return data, [
            Finding(
                "WARNING",
                "CAD001",
                "CAD inspection manual review required",
                "This image is an engineering-positive CAD inspection screenshot, "
                "not a conventional 2D drawing. Route it to the dedicated CAD "
                "inspection review workflow. No 2D drawing checks were run.",
            )
        ], 0

    # A raster image must pass screening before the normal drawing checks run.
    validation_status = "not_checked"

    if data.source == "image":
        for note in data.notes:
            if note.startswith("Image validation:"):
                if "likely_drawing" in note:
                    validation_status = "likely_drawing"
                elif "not_engineering" in note:
                    validation_status = "not_engineering"
                elif "needs_review" in note:
                    validation_status = "needs_review"
                elif "insufficient_evidence" in note:
                    validation_status = "insufficient_evidence"

    if data.source == "image" and validation_status != "likely_drawing":
        not_engineering = validation_status == "not_engineering"
        message = (
            "This image does not appear to be a valid engineering drawing. "
            "Please upload an engineering drawing."
            if not_engineering else
            "The image could not be confidently identified as an engineering drawing. "
            "Please review it manually. No drawing checks were run."
        )
        fallback_notice = classifier_fallback_notice(data.notes)
        if fallback_notice:
            message = f"{message} {fallback_notice}"
        return data, [
            Finding(
                "WARNING",
                "IMG001",
                "Not an engineering drawing" if not_engineering else "Manual image review required",
                message,
            )
        ], 0

    # Run the long-standing deterministic checks first, then add only the
    # relevant CAD or raster evidence for this input source.
    findings = run_rules(data, cfg, category)
    record_check_group("rules", findings)
    if data.source == "dxf":
        geometry_findings = run_geometry(data, cfg, category)
        findings += geometry_findings
        record_check_group("geometry", geometry_findings)
        # Native dimension integrity checks use CAD definition points and
        # never infer missing design intent from geometry alone.
        findings += run_dimension_intelligence(data, cfg)
        # Additional feature and tolerance analysis is additive: the existing
        # geometry/rule checks above remain unchanged.
        findings += run_hole_pattern_intelligence(data, cfg)
        findings += run_tolerance_intelligence(data, cfg)
        # Completeness of the dimensioning (overall size, radii, angles, chains, hole quantity/position).
        dimension_findings = run_dimension_checks(data, cfg, category)
        findings += dimension_findings
        record_check_group("dimensions", dimension_findings)
    if data.source in ("dxf", "pdf"):      # these read drawing text, which CAD and text PDFs provide
        tolerance_findings = run_tolerance_checks(data, cfg, category)
        findings += tolerance_findings
        record_check_group("tolerances", tolerance_findings)
        note_findings = run_note_checks(data, cfg, category)
        findings += note_findings
        record_check_group("notes", note_findings)

    # G025: dimension entities skipped during extraction
    if data.source == "dxf":
        skipped_dimensions = [
            note for note in data.notes
            if note.startswith("Skipped DIMENSION:")
        ]

        if skipped_dimensions:
            findings.append(Finding(
                "WARNING",
                "G025",
                "Dimension entities skipped during extraction",
                (
                    f"{len(skipped_dimensions)} DIMENSION entity/entities "
                    "could not be extracted because of invalid or unsupported "
                    "data. Manual verification is required."
                ),
                evidence="\n".join(skipped_dimensions),
                suggested_verification=(
                    "Open the original DXF in a CAD application and inspect "
                    "the skipped dimension entities."
                ),
            ))
        record_check_outcome("G025", 1 if skipped_dimensions else 0)

    for n in data.notes:
        if n.startswith(("PDF input", "Image input", "Scanned", "OCR")):
            findings.append(Finding("WARNING" if n.startswith("Scanned") else "SUGGESTION",
                                    "X001", "Input limitation", n))
    
    associations_by_dimension = {
        association["dimension_index"]: association
        for association in data.dimension_associations
    }
    associated_dimensions = {
        dimension_index
        for dimension_index, association in associations_by_dimension.items()
        if association.get("confidence", 0.0) >= MIN_ASSOCIATION_CONFIDENCE
    }

    for index, dimension in enumerate(data.dimension_predictions, 1):
        low_confidence = (
            dimension.needs_review
            or dimension.confidence is None
            or dimension.confidence < REVIEW_CONFIDENCE
        )
        confidence_evidence = (
            f"confidence={dimension.confidence:.2f}"
            if dimension.confidence is not None else "confidence unavailable"
        )
        if dimension.needs_review:
            confidence_evidence += "; parser marked the reading for manual review"
        nominal_text = dimension.value_text or f"{dimension.value:g}"
        tolerance_text = ""
        if dimension.tolerance_upper is not None or dimension.tolerance_lower is not None:
            deviations = [
                f"{value:+g}" for value in
                (dimension.tolerance_upper, dimension.tolerance_lower)
                if value is not None
            ]
            tolerance_text = f" with tolerance {'/'.join(deviations)}"
        findings.append(Finding(
            "SUGGESTION",
            "AI001",
            "Dimension needs manual review" if low_confidence else "AI dimension candidate",
            f"OCR read '{dimension.raw_text}' as {nominal_text} "
            f"{dimension.unit or 'units'} ({dimension.dtype}){tolerance_text}; "
            f"verify the text and its drawing context.",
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
            association = associations_by_dimension.get(index - 1)
            association_evidence = None
            if association is not None:
                association_evidence = (
                    f"nearest_line={association['line_index']}; "
                    f"distance_px={association['distance_px']:.2f}; "
                    f"spatial_score={association.get('spatial_score', association.get('confidence', 0.0)):.3f}"
                )
            findings.append(Finding(
                "SUGGESTION",
                "AI003",
                "Dimension association unclear",
                f"No sufficiently confident dimension-line association was found for "
                f"'{dimension.raw_text}'. A nearby line candidate may be unrelated.",
                location=dimension.location,
                evidence=association_evidence,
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

    # Audit trail: an engineer overrode the automatic image screening.
    for note in data.notes:
        match = re.search(r"Manually confirmed as an engineering drawing by (.+?)\. Automatic screening was bypassed", note)
        if match:
            findings.append(Finding(
                "SUGGESTION",
                "IMG002",
                "Manually confirmed as an engineering drawing",
                f"{match.group(1)} confirmed this image as an engineering drawing; automatic screening "
                "was bypassed. OCR text, dimension candidates and geometry are unscreened, so check each "
                "candidate against the original.",
            ))
            break

    n_refs = 0
    if db_path and data.source == "dxf":
        history_db = HistoryDB(db_path)
        try:
            h, n_refs = compare_history(data, cfg, category, history_db)
            findings += h
        finally:
            history_db.con.close()
    if previous is not None and data.source == "dxf":
        if isinstance(previous, str) and previous.startswith("saved:"):
            if not db_path:
                raise ValueError(
                    "db_path is required to compare with a saved revision."
                )
                
            revision_db = HistoryDB(db_path)
            try:
                _label, old_features = resolve_previous(
                    previous, cfg, revision_db
                )
            finally:
                revision_db.con.close()
        else:
            _label, old_features = resolve_previous(
                previous, cfg, None
            )
            
        findings += compare_revisions(
            old_features,
            revision_features(data),
            cfg,
        )

    from .ai.recommendation_engine import generate_recommendations
    findings.extend(generate_recommendations(findings))

    findings.sort(key=lambda f: ORDER[f.severity])
    return data, findings, n_refs