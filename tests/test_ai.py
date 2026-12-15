"""Test local image analysis and detector utilities without claiming model accuracy."""
import json
import pytest

from drawing_checker.ai.dimension_parser import infer_drawing_unit, parse_dimensions
from drawing_checker.ai.dataset import (
    initialize_dataset,
    split_dataset,
    validate_dataset,
)
from drawing_checker.ai.geometry_detector import (
    _relationships,
    _repeated_circle_groups,
    _symmetry_candidates,
    analyze_image,
)
from drawing_checker.ai.dimension_association import associate_dimensions
from drawing_checker.engine import load_config, verify
from drawing_checker.models import DimensionPrediction, TextInfo
from drawing_checker.pdf_input import extract_image
from drawing_checker.report import build_html
from drawing_checker.ai.evaluate import _average_precision, _iou
from drawing_checker.export import to_json


def test_dimension_parser_classifies_engineering_values_and_skips_identifiers():
    """Engineering values are classified while drawing IDs are ignored."""
    texts = [
        TextInfo("Ø20", (10, 20), confidence=0.94, bbox=(10, 20, 45, 35)),
        TextInfo("R5", (50, 20), confidence=0.88),
        TextInfo("30°", (80, 20), confidence=0.91),
        TextInfo("50.0 mm", (100, 20), confidence=0.97),
        TextInfo("8 X 45°", (130, 20), confidence=0.8),
        TextInfo("DRG NO: BRK-001", (0, 0), confidence=0.99),
    ]

    dimensions = parse_dimensions(texts, default_unit="mm")

    assert [(d.value, d.dtype) for d in dimensions] == [
        (20, "diameter"),
        (5, "radius"),
        (30, "angular"),
        (50, "linear"),
        (45, "angular"),
    ]
    assert dimensions[0].unit == "mm"
    assert dimensions[0].bbox == (10, 20, 45, 35)
    assert dimensions[0].confidence == 0.94
    assert dimensions[2].unit == "degrees"
    assert infer_drawing_unit(
        [TextInfo("Unless otherwise specified, dimensions are in inches:", (0, 0))]
    ) == "inch"


def test_image_extraction_exports_dimension_candidates_and_review_finding(
    tmp_path, monkeypatch
):
    """Raster OCR candidates flow through findings, report overlays, and JSON."""
    Image = pytest.importorskip("PIL.Image")
    image_path = tmp_path / "drawing.png"
    Image.new("RGB", (240, 120), "white").save(image_path)
    monkeypatch.setattr(
        "drawing_checker.pdf_input.recognize_text",
        lambda image: [
            TextInfo(
                "Ø20",
                (30, 40),
                confidence=0.42,
                bbox=(30, 40, 70, 55),
            )
        ],
    )
    monkeypatch.setattr(
        "drawing_checker.pdf_input.validate_drawing_image",
        lambda texts, geometry: (
            "likely_drawing",
            "Strong technical drawing evidence detected.",
            5,
        ),
    )

    data = extract_image(str(image_path))
    data, findings, _ = verify(
        str(image_path), "default", load_config(), data=data
    )
    report = build_html(data, findings, 0, "default")

    assert data.dimension_predictions[0].dtype == "diameter"
    assert data.image_size == (240, 120)
    finding = next(f for f in findings if f.code == "AI001")
    assert finding.confidence == 0.42
    assert finding.location == (50, 47.5)
    assert finding.suggested_verification
    assert any(f.code == "AI003" for f in findings)
    assert "Dimension candidates" in report
    assert "#d93025" in report
    finding.note = "Corrected value is Ø21 mm"
    reviewed_report = build_html(data, findings, 0, "default")
    assert "Corrected value is" in reviewed_report
    assert "Enter the corrected reading or symbol" in reviewed_report
    output = tmp_path / "drawing.json"
    to_json(str(output), data, findings, "default")
    exported = json.loads(output.read_text(encoding="utf-8"))
    assert exported["dimensions"][0]["type"] == "diameter"
    assert exported["text_regions"][0]["bbox"] == [30, 40, 70, 55]


def test_uncertain_image_stops_drawing_analysis_and_hides_candidates(
    tmp_path, monkeypatch
):
    """Uncertain images retain a preview but expose no drawing-analysis results."""
    Image = pytest.importorskip("PIL.Image")
    image_path = tmp_path / "ordinary.png"
    Image.new("RGB", (240, 120), "white").save(image_path)
    monkeypatch.setattr(
        "drawing_checker.pdf_input.recognize_text",
        lambda image: [TextInfo("ordinary text", (20, 20))],
    )
    monkeypatch.setattr(
        "drawing_checker.pdf_input.analyze_image",
        lambda image: {},
    )

    data = extract_image(str(image_path))
    data, findings, _ = verify(
        str(image_path), "default", load_config(), data=data
    )
    report = build_html(data, findings, 0, "default")

    assert data.preview_png_b64
    assert not data.texts
    assert not data.image_geometry
    assert not data.dimension_predictions
    assert [finding.code for finding in findings] == ["IMG001"]
    assert "No drawing checks were run." in findings[0].message
    assert "Trained classifier unavailable" in findings[0].message
    assert "heuristic screening only" in findings[0].message
    assert "No drawing checks were run." in report
    assert "Trained classifier unavailable" in report
    assert "Dimension candidates" not in report
    assert "OCR Extracted Text" not in report


def test_non_engineering_status_uses_requested_message(tmp_path):
    """A definitive non-drawing decision gets the requested upload guidance."""
    from drawing_checker.models import DrawingData

    data = DrawingData(
        path=str(tmp_path / "ordinary.png"),
        source="image",
        notes=["Image validation: not_engineering (score: 0) - Non-drawing image."],
    )
    _, findings, _ = verify(
        data.path, "default", load_config(), data=data
    )

    assert findings[0].message == (
        "This image does not appear to be a valid engineering drawing. "
        "Please upload an engineering drawing."
    )


def test_cad_inspection_image_routes_to_manual_review_without_2d_analysis(
    tmp_path, monkeypatch
):
    """CAD screenshots retain a preview but bypass OCR, geometry, and 2D checks."""
    Image = pytest.importorskip("PIL.Image")
    image_path = tmp_path / "cad-inspection.png"
    Image.new("RGB", (240, 120), "gray").save(image_path)
    monkeypatch.setattr(
        "drawing_checker.pdf_input.recognize_text",
        lambda image: pytest.fail("OCR should not run for CAD inspection routing"),
    )
    monkeypatch.setattr(
        "drawing_checker.pdf_input.analyze_image",
        lambda image: pytest.fail("2D geometry analysis should not run"),
    )

    data = extract_image(str(image_path), image_kind="cad_inspection")
    data, findings, _ = verify(
        str(image_path), "default", load_config(), data=data
    )
    report = build_html(data, findings, 0, "default")

    assert data.image_kind == "cad_inspection"
    assert data.preview_png_b64
    assert not data.texts
    assert not data.dimension_predictions
    assert not data.image_geometry
    assert [finding.code for finding in findings] == ["CAD001"]
    assert "dedicated CAD inspection review workflow" in findings[0].message
    assert "No 2D drawing checks were run." in report
    assert "Title block" not in report
    assert "Dimension candidates" not in report


def test_geometry_relationships_and_repeated_circles_are_scale_free():
    """Primitive relationships and repeated circles use pixel-only evidence."""
    lines = [
        {"angle_deg": 0.5},
        {"angle_deg": 179.0},
        {"angle_deg": 90.5},
    ]
    circles = [
        {"diameter_px": 20.0},
        {"diameter_px": 21.0},
        {"diameter_px": 45.0},
    ]

    parallel, perpendicular = _relationships(lines)
    groups = _repeated_circle_groups(circles)

    assert [0, 1] in parallel
    assert [0, 2] in perpendicular
    assert groups == [{"circle_indices": [0, 1], "mean_diameter_px": 20.5}]


def test_image_geometry_reports_pixel_units_without_claiming_calibration():
    """Raster analysis exposes geometry candidates without implying scale."""
    Image = pytest.importorskip("PIL.Image")

    geometry = analyze_image(Image.new("RGB", (240, 120), "white"))

    assert geometry["units"] == "pixels"
    assert geometry["scale_calibrated"] is False
    assert set(geometry) >= {
        "lines",
        "circles",
        "arcs",
        "polygons",
        "rectangles",
        "slots",
        "repeated_circle_groups",
        "symmetry_candidates",
    }


def test_dataset_validation_and_split_are_reproducible(tmp_path):
    """Valid YOLO labels produce stable train/validation/test manifests."""
    Image = pytest.importorskip("PIL.Image")
    root = initialize_dataset(tmp_path / "dataset", classes=["dimension", "hole"])
    for index in range(10):
        Image.new("RGB", (40, 30), "white").save(
            root / "images" / f"part_{index}.png"
        )
        (root / "labels" / f"part_{index}.txt").write_text(
            "1 0.5 0.5 0.25 0.25\n", encoding="utf-8"
        )

    checked = validate_dataset(root)
    split_a = split_dataset(root, tmp_path / "split_a", seed=7)
    split_b = split_dataset(root, tmp_path / "split_b", seed=7)

    assert len(checked["images"]) == 10
    assert split_a == split_b
    assert [len(split_a["splits"][name]) for name in ("train", "validation", "test")] == [7, 1, 2]


def test_dataset_split_keeps_document_groups_together(tmp_path):
    """Pages grouped as one source drawing never cross dataset splits."""
    Image = pytest.importorskip("PIL.Image")
    root = initialize_dataset(tmp_path / "grouped", classes=["dimension"])
    rows = ["image,group"]
    for index in range(6):
        relative = f"part_{index}.png"
        Image.new("RGB", (20, 20), "white").save(root / "images" / relative)
        (root / "labels" / f"part_{index}.txt").write_text("", encoding="utf-8")
        rows.append(f"images/{relative},drawing_{index // 2}")
    (root / "groups.csv").write_text("\n".join(rows), encoding="utf-8")

    manifest = split_dataset(root, tmp_path / "grouped_splits", seed=3)

    image_split = {
        image: split
        for split, images in manifest["splits"].items()
        for image in images
    }
    for index in range(0, 6, 2):
        assert image_split[f"images/part_{index}.png"] == image_split[f"images/part_{index + 1}.png"]


def test_detection_metrics_use_iou_and_interpolated_ap():
    """Evaluation metrics use the expected box overlap and AP calculations."""
    assert _iou([0, 0, 10, 10], [5, 5, 15, 15]) == pytest.approx(1 / 7)
    assert _average_precision([1, 0], [0, 1], 1) == pytest.approx(1.0)


def test_circle_symmetry_is_a_candidate_not_an_error():
    """Symmetry is emitted for review rather than classified as a defect."""
    circles = [
        {"center": [10, 20], "radius_px": 5},
        {"center": [30, 20], "radius_px": 5},
    ]

    candidates = _symmetry_candidates(circles)

    assert any(candidate["axis"] == "vertical" for candidate in candidates)


def test_dimension_line_link_is_labeled_as_proximity_only():
    """Spatial proximity alone is not represented as a confirmed association."""
    dimension = DimensionPrediction(
        value=50,
        unit="mm",
        dtype="linear",
        raw_text="50",
        confidence=0.9,
        location=(50, 50),
        bbox=(40, 45, 60, 55),
    )
    lines = [{"start": [0, 54], "end": [100, 54], "angle_deg": 0}]

    associations = associate_dimensions([dimension], lines)

    assert associations[0]["line_index"] == 0
    assert associations[0]["method"] == "spatial_proximity_only"
    assert associations[0]["confidence"] <= 0.5


def test_unconfirmed_image_with_missing_tesseract_hides_geometry(
    tmp_path, monkeypatch
):
    """Without OCR, geometry may screen but is withheld until drawing confirmation."""
    Image = pytest.importorskip("PIL.Image")
    image_path = tmp_path / "drawing.jpg"
    Image.new("RGB", (200, 100), "white").save(image_path)

    def missing_ocr(_image):
        """Simulate an unavailable local Tesseract installation."""
        raise RuntimeError("Tesseract is not installed")

    geometry = {
        "units": "pixels",
        "lines": [{"start": [0, 0], "end": [10, 0]}],
    }
    analyzed_images = []
    monkeypatch.setattr("drawing_checker.pdf_input.recognize_text", missing_ocr)
    monkeypatch.setattr(
        "drawing_checker.pdf_input.analyze_image",
        lambda image: analyzed_images.append(image) or geometry,
    )
    data = extract_image(str(image_path))

    assert analyzed_images
    assert not data.image_geometry
    assert not data.texts
    assert any("OCR unavailable" in note for note in data.notes)
    assert any("Image validation: insufficient_evidence" in note for note in data.notes)
