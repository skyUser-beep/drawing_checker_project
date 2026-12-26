from pathlib import Path
from types import SimpleNamespace

import pytest
from PIL import Image, ImageDraw
from fastapi.testclient import TestClient

from drawing_checker import api as api_module, pdf_input
from drawing_checker.ai import dimension_parser, ocr_engine, text_regions
from drawing_checker.ai.geometry_detector import _merge_line_segments, analyze_image
from drawing_checker.engine import load_config, verify
from drawing_checker.models import DimensionPrediction, DrawingData, TextInfo


DIAMETER = "\u00d8"
PLUS_MINUS = "\u00b1"


@pytest.mark.parametrize(
    ("raw", "value_text", "dtype", "upper", "lower"),
    [
        (DIAMETER + " 2.75 +.02", "2.75", "diameter", 0.02, None),
        (DIAMETER + ".315 +.003", ".315", "diameter", 0.003, None),
        ("1.120 +.005", "1.120", "linear", 0.005, None),
        ("1.375 +.005", "1.375", "linear", 0.005, None),
        (".450 +.005", ".450", "linear", 0.005, None),
        ("800.010", "800.010", "linear", None, None),
        ("50 +0.2/-0.1", "50", "linear", 0.2, -0.1),
        ("50 -.1/+0.2", "50", "linear", 0.2, -0.1),
        ("50 \u2212.1/+0.2", "50", "linear", 0.2, -0.1),
        ("8X " + DIAMETER + ".210", ".210", "diameter", None, None),
        ("45\u00b0", "45", "angular", None, None),
        ("2.50 mm", "2.50", "linear", None, None),
        ('2.50"', "2.50", "linear", None, None),
    ],
)
def test_dimension_parser_preserves_source_precision_and_signed_tolerances(
    raw, value_text, dtype, upper, lower
):
    prediction = dimension_parser.parse_dimensions(
        [TextInfo(raw, (12, 24), confidence=0.96, raw_text=raw)]
    )[0]

    assert prediction.raw_text == raw
    assert prediction.value_text == value_text
    assert prediction.dtype == dtype
    assert prediction.tolerance_upper == upper
    assert prediction.tolerance_lower == lower
    assert prediction.needs_review is False


def test_ambiguous_or_incomplete_ocr_is_not_confirmed_as_a_dimension():
    assert dimension_parser.parse_dimensions([
        TextInfo("1.120 +", (0, 0), confidence=0.99)
    ]) == []
    assert dimension_parser.parse_dimensions([
        TextInfo("+.005", (0, 0), confidence=0.99)
    ]) == []
    assert dimension_parser.parse_dimensions([
        TextInfo(PLUS_MINUS + "0.005", (0, 0), confidence=0.99)
    ]) == []
    assert dimension_parser.parse_dimensions([
        TextInfo("Angles: +/- 0.5 degrees", (0, 0), confidence=0.99)
    ]) == []
    assert dimension_parser.parse_dimensions([
        TextInfo("Tolerance: " + PLUS_MINUS + "0.005", (0, 0), confidence=0.99)
    ]) == []

    raw = "05.90"
    normalized = ocr_engine.normalize_ocr_text(raw)
    prediction = dimension_parser.parse_dimensions([
        TextInfo(normalized, (0, 0), confidence=0.99, raw_text=raw)
    ])[0]
    assert prediction.raw_text == raw
    assert prediction.value_text == "5.90"
    assert prediction.dtype == "diameter"
    assert prediction.needs_review is True
    assert ocr_engine.normalize_ocr_text("800.010") == "800.010"
    assert ocr_engine.normalize_ocr_text(".450") == ".450"

    raw_decimal = ". 450 + . 005"
    normalized_decimal = ocr_engine.normalize_ocr_text(raw_decimal)
    decimal_prediction = dimension_parser.parse_dimensions([
        TextInfo(normalized_decimal, (0, 0), confidence=0.8, raw_text=raw_decimal)
    ])[0]
    assert decimal_prediction.value_text == ".450"
    assert decimal_prediction.tolerance_upper == 0.005
    assert decimal_prediction.needs_review is True


def test_diameter_style_makes_lookalike_linear_value_manual_review_only():
    predictions = dimension_parser.parse_dimensions([
        TextInfo(DIAMETER + ".281", (0, 0), confidence=0.98),
        TextInfo(DIAMETER + ".315", (0, 20), confidence=0.98),
        TextInfo("6.281", (0, 40), confidence=0.98),
    ])
    suspicious = next(prediction for prediction in predictions if prediction.value_text == "6.281")

    assert suspicious.needs_review is True
    assert suspicious.confidence == 0.98


def test_ocr_line_keeps_original_text_and_uses_weakest_word_confidence():
    lines = ocr_engine._build_lines([
        {"text": DIAMETER + ".450", "conf": 98, "x0": 10, "y0": 10, "x1": 35, "y1": 20},
        {"text": "-.005", "conf": 30, "x0": 40, "y0": 10, "x1": 65, "y1": 20},
    ])

    assert len(lines) == 1
    assert lines[0].text == DIAMETER + ".450 -.005"
    assert lines[0].raw_text == lines[0].text
    assert lines[0].confidence == 0.3


def test_low_confidence_region_ocr_preserves_tolerance_signs(monkeypatch):
    class FakeTesseract:
        @staticmethod
        def image_to_data(*args, **kwargs):
            return {"text": ["-.450", "+.005"], "conf": ["20", "30"]}

    monkeypatch.setattr(text_regions, "find_text_regions", lambda gray: [(0, 0, 40, 15)])
    words = text_regions.recognize_regions(
        Image.new("RGB", (100, 50), "white"),
        FakeTesseract(),
        SimpleNamespace(DICT=object()),
    )

    assert words[0]["text"] == "-.450 +.005"
    assert words[0]["conf"] == 20


def test_uncertain_dimension_creates_manual_review_finding():
    prediction = DimensionPrediction(
        value=5.9,
        unit="inch",
        dtype="diameter",
        raw_text="05.90",
        confidence=0.99,
        location=(10, 10),
        bbox=(0, 0, 20, 10),
        value_text="5.90",
        needs_review=True,
    )
    data = DrawingData(
        path="scan.png",
        source="image",
        notes=["Image validation: likely_drawing"],
        dimension_predictions=[prediction],
    )

    _, findings, _ = verify(
        data.path, cfg=load_config(), data=data
    )
    finding = next(item for item in findings if item.code == "AI001")

    assert finding.title == "Dimension needs manual review"
    assert finding.status == "open"
    assert "05.90" in finding.message
    assert "5.90" in finding.message
    assert "manual review" in finding.evidence


def test_signed_tolerance_is_separate_and_visible_in_the_existing_finding():
    prediction = dimension_parser.parse_dimensions([
        TextInfo("50 +0.2/-0.1", (10, 10), confidence=0.95)
    ])[0]
    data = DrawingData(
        path="scan.png",
        source="image",
        notes=["Image validation: likely_drawing"],
        dimension_predictions=[prediction],
    )

    _, findings, _ = verify(data.path, cfg=load_config(), data=data)
    finding = next(item for item in findings if item.code == "AI001")

    assert prediction.value == 50
    assert prediction.tolerance_upper == 0.2
    assert prediction.tolerance_lower == -0.1
    assert "with tolerance +0.2/-0.1" in finding.message


def test_line_candidates_merge_duplicate_strokes_not_distinct_lines():
    def line(y):
        return {
            "start": [0.0, y],
            "end": [100.0, y],
            "length_px": 100.0,
            "angle_deg": 0.0,
        }

    merged = _merge_line_segments([line(0), line(2), line(14)], tolerance_px=4)

    assert len(merged) == 2
    assert merged[0]["start"][1] == pytest.approx(1.0)
    assert merged[1]["start"][1] == pytest.approx(14.0)


def _synthetic_geometry(scale=1):
    def p(value):
        return round(value * scale)

    image = Image.new("RGB", (p(800), p(600)), "white")
    draw = ImageDraw.Draw(image)
    draw.line((p(40), p(50), p(250), p(50)), fill="black", width=p(3))
    draw.line((p(40), p(80), p(250), p(180)), fill="black", width=p(3))
    draw.ellipse((p(100), p(220), p(180), p(300)), outline="black", width=p(3))
    draw.arc((p(250), p(200), p(390), p(340)), 0, 180, fill="black", width=p(4))
    draw.polygon(
        [(p(500), p(220)), (p(570), p(220)), (p(610), p(280)),
         (p(570), p(340)), (p(500), p(340)), (p(460), p(280))],
        outline="black",
        width=p(3),
    )
    draw.rounded_rectangle(
        (p(350), p(420), p(650), p(480)),
        radius=p(30),
        outline="black",
        width=p(3),
    )
    return image


def test_raster_geometry_detects_primitives_without_duplicate_objects():
    result = analyze_image(_synthetic_geometry())
    scaled = analyze_image(_synthetic_geometry(scale=2))

    for geometry in (result, scaled):
        assert geometry["units"] == "pixels"
        assert geometry["scale_calibrated"] is False
        assert len(geometry["circles"]) == 1
        assert len(geometry["arcs"]) == 1
        assert len(geometry["polygons"]) == 1
        assert len(geometry["slots"]) == 1
        assert len(geometry["lines"]) < 18
    assert abs(len(result["lines"]) - len(scaled["lines"])) <= 1
    for key in ("circles", "arcs", "polygons", "slots"):
        assert len(result[key]) == len(scaled[key])


def test_image_extraction_and_scanned_pdf_keep_ocr_source_text(tmp_path, monkeypatch):
    raw = "05.90"
    recognized = TextInfo(
        ocr_engine.normalize_ocr_text(raw),
        (10, 20),
        confidence=0.4,
        bbox=(10, 20, 30, 30),
        raw_text=raw,
    )
    monkeypatch.setattr(pdf_input, "classifier_available", lambda: False)
    monkeypatch.setattr(pdf_input, "recognize_text", lambda image: [recognized])
    monkeypatch.setattr(
        pdf_input, "validate_drawing_image",
        lambda texts, geometry=None: ("likely_drawing", "synthetic input", 0.9),
    )
    monkeypatch.delenv("DC_SYMBOL_MODEL", raising=False)

    image_path = tmp_path / "scan.png"
    Image.new("RGB", (320, 240), "white").save(image_path)
    data = pdf_input.extract_image(str(image_path))

    assert data.texts[0].raw_text == raw
    assert data.dimension_predictions[0].raw_text == raw
    assert data.dimension_predictions[0].needs_review is True
    assert data.image_geometry["units"] == "pixels"
    assert data.image_geometry["scale_calibrated"] is False

    monkeypatch.setattr(pdf_input, "recognize_text", lambda image: [recognized])
    scanned_text = pdf_input._ocr_image(SimpleNamespace(height=240))
    assert scanned_text[0].raw_text == raw
    assert scanned_text[0].pos == (10, 220)


def test_existing_dxf_review_signoff_and_pdf_report_workflow(tmp_path):
    app = api_module.create_api_app(data_dir=str(tmp_path), dist=Path("frontend/dist"))
    fixture = Path("benchmarks/dxf_suite/hole_diameter_missing.dxf").read_bytes()

    with TestClient(app) as client:
        created = client.post(
            "/api/check",
            files={"file": ("hole_diameter_missing.dxf", fixture, "application/dxf")},
            data={"category": "bracket", "use_history": "false"},
        )
        assert created.status_code == 200
        run_id = created.json()["id"]
        detail = client.get(f"/api/runs/{run_id}").json()
        error_indexes = [
            index for index, finding in enumerate(detail["findings"])
            if finding["severity"] == "ERROR" and finding["status"] == "open"
        ]
        assert error_indexes
        for finding_index in error_indexes:
            reviewed = client.patch(
                f"/api/runs/{run_id}/findings/{finding_index}",
                json={"status": "corrected", "note": "Regression test review"},
            )
            assert reviewed.status_code == 200
            assert reviewed.json()["finding"]["status"] == "corrected"

        signed = client.post(
            f"/api/runs/{run_id}/signoff",
            json={"engineer": "Regression Test"},
        )
        assert signed.status_code == 200
        assert signed.json()["signoff"] == "Regression Test"

        report = client.get(f"/api/runs/{run_id}/report.pdf")
        assert report.status_code == 200
        assert report.content.startswith(b"%PDF-")
