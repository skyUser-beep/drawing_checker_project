import json
from io import StringIO
from pathlib import Path

import ezdxf
import pymupdf
import pytest
from fastapi.testclient import TestClient

from drawing_checker import cli
from drawing_checker import pdf_input
from drawing_checker.ai.dimension_association import associate_dimensions
from drawing_checker.ai.dimension_parser import parse_dimensions
from drawing_checker.ai.recommendation_engine import generate_recommendations
from drawing_checker.ai.view_detector import detect_view_regions
from drawing_checker.ai.text_blocks import callout_blocks
from drawing_checker.dimension_checks import check_hole_positions
from drawing_checker.datum_references import extract_datum_references
from drawing_checker.engine import load_config, verify
from drawing_checker.extractor import extract
from drawing_checker.geometry import (
    attach_geometry_highlights,
    _find_duplicate_lines,
    _find_overlapping_lines,
    _find_overlapping_texts,
    run_image_text_checks,
)
from drawing_checker.history import (
    ApprovedDrawingExists,
    HistoryDB,
    RevisionAlreadyExists,
)
from drawing_checker.intelligence.tolerance_analyzer import parse_tolerance_annotation
from drawing_checker.models import (
    ArcInfo,
    CircleInfo,
    DimensionPrediction,
    DimInfo,
    DrawingData,
    Finding,
    LineInfo,
    PolylineInfo,
    TextInfo,
)
from drawing_checker.note_checks import run_note_checks
from drawing_checker.report import build_html, build_preview, render_svg
from drawing_checker.report_pdf import build_pdf
from drawing_checker.export import to_json
from drawing_checker.review import ReviewStore
from drawing_checker.revision import compare_revisions, revision_features
from drawing_checker.rules import run_rules
from drawing_checker.tolerance_checks import run_tolerance_checks
from drawing_checker.api import create_api_app, image_overlay


def test_image_overlap_reports_one_group_for_transitive_overlaps():
    data = DrawingData(
        path="scan.png",
        source="image",
        texts=[
            TextInfo("one", (10, 10), bbox=(0, 0, 10, 10)),
            TextInfo("two", (18, 10), bbox=(4, 0, 14, 10)),
            TextInfo("three", (26, 10), bbox=(8, 0, 18, 10)),
            TextInfo("separate", (50, 50), bbox=(45, 45, 55, 55)),
        ],
    )

    groups = _find_overlapping_texts(data, {})
    findings = run_image_text_checks(data)

    assert [[item.text for item in group] for group in groups] == [
        ["one", "two", "three"]
    ]
    assert len(findings) == 1
    assert findings[0].code == "G017"
    assert "3 OCR text regions" in findings[0].message


def _write_multipage_pdf(path):
    document = pymupdf.open()
    first = document.new_page(width=200, height=100)
    first.insert_text((20, 30), "TAPPED HOLE")
    second = document.new_page(width=200, height=100)
    second.insert_text((40, 60), "50 ±30 TAPPED HOLE")
    second.set_rotation(90)
    document.save(path)
    document.close()


def test_pdf_extraction_and_findings_keep_page_local_coordinates(tmp_path, monkeypatch):
    path = tmp_path / "page-metadata-fixture.pdf"
    _write_multipage_pdf(path)
    empty_geometry = lambda _image: {}
    monkeypatch.setattr(pdf_input, "analyze_image", empty_geometry)

    data = pdf_input.extract_pdf(str(path), ocr=False)
    _, findings, _ = verify(str(path), "default", load_config(), data=data)

    assert data.page_count == 2
    assert data.page_sizes == [(200.0, 100.0), (100.0, 200.0)]
    assert {text.page_number for text in data.texts} == {1, 2}
    for text in data.texts:
        width, height = data.page_sizes[text.page_number - 1]
        assert 0 <= text.pos[0] <= width
        assert 0 <= text.pos[1] <= height

    thread_findings = [finding for finding in findings if finding.code == "R014"]
    assert {finding.page_number for finding in thread_findings} == {1, 2}
    tolerance_findings = [finding for finding in findings if finding.code == "T002"]
    assert tolerance_findings
    assert all(finding.page_number == 2 for finding in tolerance_findings)
    assert all(
        finding.page_number is not None
        for finding in findings
        if finding.location is not None
    )

    overlay = image_overlay(data, findings)
    assert overlay["page_count"] == 2
    assert overlay["page_sizes"] == [
        {"page_number": 1, "width": 200.0, "height": 100.0},
        {"page_number": 2, "width": 100.0, "height": 200.0},
    ]
    assert any(location["page_number"] == 2 for location in overlay["locations"])
    assert all(
        path_finding["page_number"] in (1, 2)
        for path_finding in overlay["highlight_paths"]
    )

    report_path = tmp_path / "page-aware-report.pdf"
    build_pdf(
        str(report_path),
        title=path.name,
        category="default",
        findings=[finding.to_dict() for finding in findings],
        preview=build_preview(data, findings),
        source_type="pdf",
    )
    with pymupdf.open(report_path) as report:
        assert "PDF page: 2" in "\n".join(page.get_text() for page in report)


def test_pdf_ocr_boxes_are_mapped_back_to_page_points(tmp_path, monkeypatch):
    path = tmp_path / "scanned-page-coordinate-fixture.pdf"
    document = pymupdf.open()
    document.new_page(width=200, height=100)
    document.save(path)
    document.close()
    monkeypatch.setattr(pdf_input, "analyze_image", lambda _image: {})
    monkeypatch.setattr(
        pdf_input,
        "recognize_text",
        lambda _image: [
            TextInfo("50 ±0.1", (80, 100), bbox=(80, 100, 160, 130))
        ],
    )

    data = pdf_input.extract_pdf(str(path), ocr=True)
    scale = 250 / 72

    assert data.texts[0].page_number == 1
    assert data.texts[0].pos == pytest.approx((80 / scale, 100 / scale))
    assert data.texts[0].bbox == pytest.approx(
        (80 / scale, 100 / scale, 160 / scale, 130 / scale)
    )


def test_pdf_callout_grouping_never_merges_text_across_pages():
    blocks = callout_blocks(
        [
            TextInfo("TAPPED", (5, 5), bbox=(5, 5, 30, 10), page_number=1),
            TextInfo("HOLE", (5, 14), bbox=(5, 14, 25, 19), page_number=2),
        ],
        include_page=True,
    )

    assert blocks == [("TAPPED", (5, 5), 1), ("HOLE", (5, 14), 2)]


def test_pdf_page_preview_api_serves_requested_rotated_page(tmp_path, monkeypatch):
    path = tmp_path / "api-multipage.pdf"
    _write_multipage_pdf(path)
    monkeypatch.setattr(pdf_input, "analyze_image", lambda _image: {})
    app = create_api_app(data_dir=str(tmp_path / "app-data"), dist=tmp_path / "no-frontend")

    with TestClient(app) as client:
        response = client.post(
            "/api/check",
            files={"file": (path.name, path.read_bytes(), "application/pdf")},
            data={"category": "default", "use_history": "false"},
        )
        assert response.status_code == 200
        run_id = response.json()["id"]
        details = client.get(f"/api/runs/{run_id}").json()
        assert details["preview"]["page_count"] == 2
        assert details["image"]["page_count"] == 2
        assert any(
            finding.get("page_number") == 2
            for finding in details["findings"]
        )

        page = client.get(f"/api/runs/{run_id}/pages/2.png")
        assert page.status_code == 200
        assert page.headers["content-type"] == "image/png"
        with pymupdf.open(stream=page.content, filetype="png") as rendered:
            assert rendered[0].rect.width < rendered[0].rect.height

        assert client.get(f"/api/runs/{run_id}/pages/3.png").status_code == 404


def test_finding_guidance_is_code_specific_and_keeps_engineering_review():
    tolerance_note = Finding("WARNING", "R003", "Tolerance information incomplete", "No note.")
    quantity = Finding("WARNING", "D005", "Hole quantity mismatch", "Quantity differs.")
    pattern = Finding("SUGGESTION", "HI002", "Possible equally spaced pattern", "Review spacing.")
    revision = Finding("WARNING", "REV006", "No differences found", "No differences.")
    precedence = Finding("WARNING", "T004", "Individual tolerance is looser", "Compare values.")

    assert "do not assume a standard value" in tolerance_note.suggested_verification
    assert "circles in all relevant views" in quantity.suggested_verification
    assert "heuristic does not establish a defect" in pattern.suggested_verification
    assert "not an approval or equivalence claim" in revision.suggested_verification
    assert "precedence" in precedence.suggested_verification


def test_manufacturing_finding_guidance_is_specific_to_each_rule():
    data = DrawingData(
        path="notes.dxf",
        texts=[TextInfo("BENDING WELD M6 THREAD", (0, 0))],
    )

    findings = run_note_checks(data, load_config(), "bracket")
    guidance = {
        finding.code: finding.suggested_verification
        for finding in findings
    }

    assert set(guidance) == {"M001", "M002", "M003", "M004"}
    assert "category note" in guidance["M001"]
    assert "bend radius" in guidance["M002"]
    assert "welding process" in guidance["M003"]
    assert "thread class" in guidance["M004"]
    assert len(set(guidance.values())) == 4


def test_legacy_pdf_review_decision_migrates_only_when_page_match_is_unique():
    store = ReviewStore(":memory:")
    old = Finding(
        "WARNING",
        "R014",
        "Thread designation missing",
        "Threaded-hole callout 'TAPPED HOLE' does not state a supported thread designation.",
        status="not_applicable",
        note="Not a threaded feature.",
    )
    store.remember("drawing.pdf", old)

    unique = Finding(
        old.severity,
        old.code,
        old.title,
        old.message,
        location=(20, 30),
        page_number=2,
    )
    store.apply_remembered("drawing.pdf", [unique])
    assert (unique.status, unique.note) == (old.status, old.note)

    first = Finding(old.severity, old.code, old.title, old.message, page_number=1)
    second = Finding(old.severity, old.code, old.title, old.message, page_number=2)
    store.apply_remembered("drawing.pdf", [first, second])
    assert (first.status, second.status) == ("open", "open")
    store.con.close()


def test_view_detector_sweep_preserves_neighbouring_primitive_groups():
    lines = [
        {"start": (0, 0), "end": (5, 5)},
        {"start": (12, 0), "end": (16, 5)},
        {"start": (100, 50), "end": (105, 55)},
    ]

    regions = detect_view_regions({"lines": lines}, (200, 100))

    assert regions == [{
        "label": "unclassified",
        "bbox": [0.0, 0.0, 16.0, 5.0],
        "primitive_count": 2,
        "primitive_types": ["line"],
        "review_required": True,
        "candidate_id": 1,
    }]


def test_line_overlap_sweep_preserves_layer_and_tolerance_rules():
    first = LineInfo((0, 0), (10, 0), "A")
    partial = LineInfo((8, 0), (2, 0), "A")
    endpoint_touch = LineInfo((10, 0), (12, 0), "A")
    near_parallel = LineInfo((2, 0.005), (8.02, 0.005), "A")
    other_layer = LineInfo((2, 0), (8, 0), "B")
    data = DrawingData(
        path="overlap.dxf",
        lines=[first, partial, endpoint_touch, near_parallel, other_layer]
    )

    overlaps = _find_overlapping_lines(data, {"match_tolerance": 0.01})

    assert len(overlaps) == 3
    assert overlaps[0][:2] == (first, partial)
    assert overlaps[0][3] == 6
    assert overlaps[1][:2] == (first, near_parallel)
    assert round(overlaps[1][3], 2) == 6.02
    assert overlaps[2][:2] == (partial, near_parallel)
    assert _find_overlapping_lines(
        DrawingData(
            path="duplicate.dxf",
            lines=[first, LineInfo((10, 0), (0, 0), "A")],
        ),
        {"match_tolerance": 0.01},
    ) == []


def test_duplicate_line_index_preserves_nearby_endpoint_semantics():
    original = LineInfo((0.099, 0), (10, 0), "A")
    forward_duplicate = LineInfo((0.101, 0), (10.001, 0), "A")
    reverse_duplicate = LineInfo((10.001, 0), (0.101, 0), "A")
    other_layer = LineInfo((0.101, 0), (10.001, 0), "B")
    near_start_only = LineInfo((0.101, 0), (11, 0), "A")
    data = DrawingData(
        path="duplicates.dxf",
        lines=[
            original,
            forward_duplicate,
            reverse_duplicate,
            other_layer,
            near_start_only,
        ],
    )

    duplicates = _find_duplicate_lines(data, {"match_tolerance": 0.1})

    assert duplicates == [forward_duplicate, reverse_duplicate]


def test_dxf_report_highlights_exact_affected_line_geometry(tmp_path):
    drawing_path = tmp_path / "highlight.dxf"
    document = ezdxf.new("R2010")
    document.modelspace().add_line((0, 0), (10, 0))
    document.modelspace().add_text("Duplicate", dxfattribs={"insert": (20, 5)})
    document.saveas(drawing_path)
    finding = Finding(
        "WARNING",
        "G007",
        "Duplicate line geometry",
        "Line is duplicated.",
        location=(0, 0),
        highlight_geometry=[[(0, 0), (10, 0)]],
    )
    text_finding = Finding(
        "WARNING",
        "G016",
        "Duplicate text entity",
        "Inspect this text.",
        location=(20, 5),
    )

    svg = render_svg(str(drawing_path), [finding, text_finding])

    assert '<g class="mk" id="m0"' in svg
    assert '<polyline points="' in svg
    assert 'stroke="#e8a200"' in svg
    assert '>Duplicate</text>' in svg
    assert 'fill="#e8a200">Duplicate</text>' in svg


def test_geometry_highlights_attach_exact_circle_arc_polyline_and_dimension_paths():
    data = DrawingData(
        path="entity-highlights.dxf",
        circles=[CircleInfo((0, 0), 5, "HOLES")],
        lines=[LineInfo((20, 0), (30, 0), "OUTLINE")],
        arcs=[ArcInfo((40, 0), 5, 0, 90, "OUTLINE")],
        polylines=[
            PolylineInfo([(50, 0), (60, 0), (60, 10)], False, layer="OUTLINE")
        ],
        dims=[
            DimInfo(
                "linear",
                10,
                None,
                (75, 5),
                ((75, 5), (70, 0), (80, 0)),
            ),
            DimInfo(
                "linear",
                11,
                None,
                (75, 8),
                ((75, 8), (70, 0), (80, 0)),
            ),
        ],
    )
    findings = [
        Finding("ERROR", "G001", "Missing diameter", "Check circle.", (0, 0)),
        Finding("WARNING", "G009", "Short line", "Check line.", (25, 0)),
        Finding("WARNING", "G012", "Duplicate arc", "Check arc.", (40, 0)),
        Finding("WARNING", "G026", "Self-intersection", "Check polyline.", (55, 0)),
        Finding("WARNING", "G024", "Dimension mismatch", "Check dimension.", (75, 5)),
        Finding("WARNING", "G019", "Conflicting dimensions", "Check both.", (75, 5)),
        Finding("WARNING", "T001", "Malformed tolerance", "Check tolerance.", (75, 5)),
        Finding("WARNING", "REV003", "Hole changed", "Review revision.", (0, 0)),
        Finding(
            "WARNING",
            "D005",
            "Hole quantity mismatch",
            "The callout '4X Ø10' does not match the extracted circles.",
        ),
    ]

    attach_geometry_highlights(data, findings)

    assert len(findings[0].highlight_geometry[0]) == 65
    assert findings[1].highlight_geometry == [[(20, 0), (30, 0)]]
    assert len(findings[2].highlight_geometry[0]) > 2
    assert findings[3].highlight_geometry[0][0] == (50, 0)
    assert findings[4].highlight_geometry == [
        [(75, 5), (70, 0)],
        [(75, 5), (80, 0)],
        [(70, 0), (80, 0)],
    ]
    assert len(findings[5].highlight_geometry) == 6
    assert findings[6].highlight_geometry
    assert len(findings[7].highlight_geometry[0]) == 65
    assert findings[8].highlight_geometry is None


def test_hole_quantity_highlight_marks_only_the_exact_callout_region():
    data = DrawingData(
        path="quantity-callout.png",
        source="image",
        texts=[
            TextInfo("4X Ø10", (15, 15), bbox=(10, 10, 20, 20)),
            TextInfo("Ø10", (45, 15), bbox=(40, 10, 50, 20)),
        ],
    )
    finding = Finding(
        "WARNING",
        "D005",
        "Hole quantity mismatch",
        "The callout '4X Ø10' states 4 holes, but 3 matching model-space circles are drawn.",
    )

    attach_geometry_highlights(data, [finding])

    assert finding.highlight_geometry == [
        [(10, 10), (20, 10), (20, 20), (10, 20), (10, 10)]
    ]


def test_revision_geometry_findings_highlight_current_changed_entities():
    old = DrawingData(
        path="old.dxf",
        units="mm",
        title_block={"drawing_no": "P-1", "revision": "A"},
        bbox=(0, 0, 20, 20),
        lines=[LineInfo((0, 0), (5, 0), "OUTLINE")],
        polylines=[PolylineInfo([(0, 5), (5, 5), (5, 10)], False, layer="OUTLINE")],
        arcs=[ArcInfo((10, 10), 3, 0, 90, "FEATURE")],
    )
    new = DrawingData(
        path="new.dxf",
        units="mm",
        title_block={"drawing_no": "P-1", "revision": "B"},
        bbox=(0, 0, 20, 20),
        lines=[LineInfo((0, 0), (6, 0), "OUTLINE")],
        polylines=[PolylineInfo([(0, 5), (6, 5), (5, 10)], False, layer="OUTLINE")],
        arcs=[ArcInfo((10, 10), 4, 0, 90, "FEATURE")],
    )

    findings = compare_revisions(revision_features(old), revision_features(new))
    attach_geometry_highlights(new, findings)
    by_code = {finding.code: finding for finding in findings}

    assert by_code["REV007"].location == (0.0, 0.0)
    assert by_code["REV007"].highlight_geometry == [[(0, 0), (6, 0)]]
    assert by_code["REV008"].highlight_geometry
    assert by_code["REV009"].highlight_geometry


def test_raster_entity_highlight_uses_source_text_bbox():
    data = DrawingData(
        path="overlap.png",
        source="image",
        image_size=(100, 100),
        preview_png_b64="data",
        notes=["Image validation: likely_drawing"],
        texts=[TextInfo("overlap", (15, 15), bbox=(10, 10, 20, 20))],
    )
    finding = Finding(
        "SUGGESTION",
        "G017",
        "Overlapping text regions",
        "Review OCR boxes.",
        location=(15, 15),
    )

    report = build_html(data, [finding], 0, "default")

    assert finding.highlight_geometry == [
        [(10, 10), (20, 10), (20, 20), (10, 20), (10, 10)]
    ]
    overlay = image_overlay(data, [finding])
    assert overlay["highlight_paths"] == [
        {
            "finding": 0,
            "code": "G017",
            "severity": "SUGGESTION",
            "paths": finding.highlight_geometry,
        }
    ]
    assert overlay["locations"] == [
        {"finding": 0, "x": 15, "y": 15, "severity": "SUGGESTION"}
    ]
    assert "aria-label='Detected dimension text locations'" in report
    assert "points='10.00,10.00 20.00,10.00 20.00,20.00 10.00,20.00 10.00,10.00'" in report


def test_verify_attaches_geometry_highlights_to_generated_findings(tmp_path):
    drawing_path = tmp_path / "pipeline-highlights.dxf"
    document = ezdxf.new("R2010")
    modelspace = document.modelspace()
    modelspace.add_circle((0, 0), 5)
    modelspace.add_line((20, 0), (20.001, 0))
    document.saveas(drawing_path)

    _, findings, _ = verify(str(drawing_path), "default", load_config())
    by_code = {finding.code: finding for finding in findings}

    assert len(by_code["G001"].highlight_geometry[0]) == 65
    assert by_code["G009"].highlight_geometry == [[(20.0, 0.0), (20.001, 0.0)]]


def test_nearby_dimension_feature_remains_unverified():
    dimension = DimensionPrediction(
        value=10,
        unit=None,
        dtype="diameter",
        raw_text="10",
        confidence=0.9,
        location=(15, 20),
        bbox=(12, 18, 18, 22),
    )
    associations = associate_dimensions(
        [dimension],
        [{"start": (12, 20), "end": (14, 20)}],
        {"circles": [{"center": (20, 20), "radius_px": 5}]},
    )

    assert len(associations) == 1
    candidate = associations[0]
    assert candidate["method"] == "nearby_feature_review_candidate"
    assert candidate["feature_type"] == "circle"
    assert candidate["review_required"] is True
    assert candidate["verified"] is False
    assert candidate["confidence"] < 0.25


def test_dimension_parser_preserves_explicit_quantity_and_deduplication():
    predictions = parse_dimensions(
        [
            TextInfo(
                "4X Ø6 ±0.10",
                (5, 5),
                confidence=0.80,
                bbox=(0, 0, 20, 10),
            ),
            TextInfo(
                "4X Ø6 ±0.10",
                (5, 5),
                confidence=0.95,
                bbox=(0, 0, 20, 10),
            ),
            TextInfo(
                "3X Ø6 ±0.10",
                (5, 5),
                confidence=0.99,
                bbox=(0, 0, 20, 10),
            ),
            TextInfo("Ø8", (30, 5), confidence=0.90, bbox=(25, 0, 35, 10)),
            TextInfo("2.5X Ø10", (45, 5), confidence=0.90, bbox=(40, 0, 50, 10)),
            TextInfo("0X Ø10", (55, 5), confidence=0.90, bbox=(50, 0, 60, 10)),
        ]
    )

    assert [prediction.quantity for prediction in predictions] == [4, 3, None, None, None]
    assert predictions[0].confidence == 0.95
    assert predictions[0].tolerance_upper == 0.1
    assert predictions[0].to_dict()["quantity"] == 4
    assert predictions[3].needs_review is True
    assert predictions[4].needs_review is True
    api_dimensions = image_overlay(
        DrawingData(
            path="quantity.png",
            source="image",
            dimension_predictions=predictions,
        ),
        [],
    )["dimensions"]
    assert api_dimensions[0]["quantity"] == 4
    html = build_html(
        DrawingData(
            path="quantity.png",
            source="image",
            dimension_predictions=predictions,
            notes=["Image validation: likely_drawing"],
        ),
        findings=[],
        n_refs=0,
        category="default",
    )
    assert "<th>Quantity</th>" in html
    assert "<td>4</td>" in html


def test_tolerance_parser_handles_explicit_deviations_and_guarded_limits():
    symmetric = parse_tolerance_annotation("50 ±0.10")
    bilateral = parse_tolerance_annotation("50 +0.20/-0.10")
    upper_only = parse_tolerance_annotation("50 +0.20")
    lower_only = parse_tolerance_annotation("50 -0.10")
    limits = parse_tolerance_annotation("50.10/49.90", nominal=50.0)
    invalid = parse_tolerance_annotation("50 ±-0.10")

    assert (symmetric.upper, symmetric.lower, symmetric.kind) == (0.1, -0.1, "symmetric")
    assert (bilateral.upper, bilateral.lower, bilateral.kind) == (0.2, -0.1, "bilateral")
    assert (upper_only.upper, upper_only.lower, upper_only.kind) == (0.2, 0.0, "unilateral_upper")
    assert (lower_only.upper, lower_only.lower, lower_only.kind) == (0.0, -0.1, "unilateral_lower")
    assert (round(limits.upper, 8), round(limits.lower, 8), limits.kind) == (
        0.1,
        -0.1,
        "limits",
    )
    assert parse_tolerance_annotation("50.10/49.90") is None
    assert parse_tolerance_annotation("50.10/49.90", nominal=51.0) is None
    assert invalid.kind == "invalid_symmetric_sign"
    assert parse_tolerance_annotation("50 +/-") is None


def test_tolerance_checks_validate_slash_separated_bilateral_deviations():
    data = DrawingData(
        path="bilateral-tolerance.dxf",
        units="mm",
        texts=[
            TextInfo("GENERAL TOLERANCE ±1", (0, 0)),
            TextInfo("10 +6/-5.3", (10, 5)),
        ],
    )

    findings = run_tolerance_checks(data, {}, "default")

    assert {finding.code for finding in findings} == {"T002", "T003", "T004"}


def test_tolerance_precedence_and_configured_standard_table():
    tiered = DrawingData(
        path="tiered-tolerance.dxf",
        units="mm",
        texts=[
            TextInfo("GENERAL TOLERANCE ±0.1", (0, 0)),
            TextInfo(".XX ±0.01", (0, 5)),
            TextInfo("10.00 ±0.05", (10, 5)),
        ],
    )
    tier_findings = run_tolerance_checks(tiered, {}, "default")
    tier_finding = next(item for item in tier_findings if item.code == "T004")
    assert "general=0.01" in tier_finding.evidence

    custom_config = {
        "general_tolerance_standards": [
            {
                "name": "Local verified class table",
                "pattern": r"LOCAL TOL ([AB])",
                "units": "mm",
                "class_group": 1,
                "table_key": "local_linear",
            }
        ],
        "local_linear": {
            "ranges": [[0, 20]],
            "a": [0.05],
            "b": [0.1],
        },
    }
    configured = DrawingData(
        path="configured-standard.dxf",
        units="mm",
        texts=[
            TextInfo("LOCAL TOL A", (0, 0)),
            TextInfo("10 ±0.2", (10, 5)),
        ],
    )
    standard_findings = run_tolerance_checks(
        configured,
        custom_config,
        "default",
    )
    standard_finding = next(item for item in standard_findings if item.code == "T004")
    assert "configured tolerance table" in standard_finding.standard_reference
    assert "general=0.05" in standard_finding.evidence


def test_recommendations_only_summarize_ai_review_items():
    finding = Finding("SUGGESTION", "AI001", "Dimension candidate", "Verify source text.")

    recommendations = generate_recommendations([finding])

    assert len(recommendations) == 1
    assert recommendations[0].code == "AI004"
    assert "before accepting any interpretation" in recommendations[0].message
    assert generate_recommendations([]) == []


def test_finding_families_receive_safe_guidance_without_overriding_specific_text():
    cases = [
        ("R003", "Tolerance information incomplete"),
        ("D006", "Hole position needs dimension verification"),
        ("DI003", "Dimension points disagree"),
        ("G007", "Duplicate line geometry"),
        ("T005", "Conflicting tolerance statements"),
        ("HI006", "Inconsistent circular feature spacing"),
        ("H002", "Material differs from similar parts"),
        ("REV003", "Hole moved"),
        ("AI001", "OCR dimension candidate"),
        ("IMG001", "Image needs review"),
        ("CAD001", "CAD inspection required"),
        ("X001", "Input limitation"),
    ]

    findings = [
        Finding("WARNING", code, title, "Needs review.")
        for code, title in cases
    ]
    explicit = Finding(
        "WARNING",
        "R003",
        "Tolerance information incomplete",
        "Needs review.",
        suggested_verification="Use the existing project-specific instruction.",
    )

    assert all(item.suggested_verification for item in findings)
    assert findings[0].suggested_verification.startswith(
        "Tolerance information incomplete:"
    )
    assert "authoritative source" in findings[4].suggested_verification
    assert "both source files" in findings[7].suggested_verification
    assert explicit.suggested_verification == "Use the existing project-specific instruction."


def test_batch_preserves_nested_paths_disambiguates_reports_and_continues_errors(
    tmp_path, monkeypatch, capsys
):
    source = tmp_path / "source"
    first_folder = source / "first"
    second_folder = source / "second"
    first_folder.mkdir(parents=True)
    second_folder.mkdir()
    (first_folder / "part.dxf").touch()
    (first_folder / "part.pdf").touch()
    (second_folder / "broken.dxf").touch()
    output = tmp_path / "reports"
    processed = []

    def fake_check_one(path, category, cfg, db, out_html, out_json=None, **kwargs):
        processed.append(Path(path).name)
        if Path(path).name == "broken.dxf":
            raise ValueError("controlled invalid-file failure")
        Path(out_html).write_text("report", encoding="utf-8")
        Path(out_json).write_text("{}", encoding="utf-8")
        return None, [], 0

    monkeypatch.setattr(cli, "_check_one", fake_check_one)

    cli.main(["batch", str(source), "--out-dir", str(output)])

    assert processed == ["part.dxf", "part.pdf", "broken.dxf"]
    assert (output / "first" / "part.html").is_file()
    assert (output / "first" / "part.pdf.html").is_file()
    assert (output / "first" / "part.json").is_file()
    assert (output / "first" / "part.pdf.json").is_file()
    summary = (output / "summary.csv").read_text(encoding="utf-8-sig")
    normalized_summary = summary.replace("\\", "/")
    assert "first/part.dxf" in normalized_summary
    assert "first/part.pdf" in normalized_summary
    assert "FAILED: controlled invalid-file failure" in summary
    assert "broken.dxf" in capsys.readouterr().out


def test_pdf_audit_history_survives_report_pagination(tmp_path):
    output = tmp_path / "paged-report.pdf"
    findings = [
        Finding(
            "SUGGESTION",
            "G017",
            "Overlapping text regions",
            f"Region {index} needs review.",
            finding_id=f"finding-{index:04d}",
        ).to_dict()
        for index in range(90)
    ]
    audit = [{
        "finding_id": "finding-0001",
        "previous_status": "open",
        "new_status": "accepted",
        "reviewer": "Pagination Engineer",
        "note": "Verified from the source drawing.",
        "changed_at": 1_767_000_000,
    }]

    build_pdf(
        str(output),
        title="paged.dxf",
        category="default",
        findings=findings,
        audit_history=audit,
        check_outcomes={
            "summary": {
                "passed": 0,
                "failed": 0,
                "not_applicable": 0,
                "skipped": 0,
                "unsupported": 0,
            },
            "checks": [
                {
                    "code": f"TEST{index:03d}",
                    "title": f"Long synthetic check {index}",
                    "status": "passed",
                    "finding_count": 0,
                    "reason": "Synthetic pagination coverage.",
                }
                for index in range(120)
            ],
        },
    )

    with pymupdf.open(output) as document:
        text = "\n".join(page.get_text() for page in document).translate(
            str.maketrans({"ﬁ": "fi", "ﬂ": "fl"})
        )
        assert document.page_count > 1

    normalized = " ".join(text.split())
    assert "Review audit history" in normalized
    assert "Pagination Engineer" in normalized
    assert "Verified from the source drawing." in normalized
    assert "finding-0001" in "".join(text.split())


def test_dxf_extraction_preserves_dimensions_notes_and_gdt(tmp_path):
    drawing_path = tmp_path / "dimensions.dxf"
    document = ezdxf.new()
    modelspace = document.modelspace()
    modelspace.add_linear_dim(base=(50, 5), p1=(0, 0), p2=(100, 0), text="100 ±0.10").render()
    modelspace.add_text("DATUM A", dxfattribs={"insert": (5, 5)})
    modelspace.new_entity(
        "TOLERANCE",
        {
            "content": "%%v%%p0.01%%vA|B(M)",
            "insert": (20, 10),
            "dimstyle": "Standard",
        },
    )
    document.saveas(drawing_path)

    data = extract(str(drawing_path), load_config()["outline_layers"])

    assert len(data.dims) == 1
    assert data.dims[0].dtype == "linear"
    assert data.dims[0].text_override == "100 ±0.10"
    assert data.dims[0].pos is not None
    assert data.fcf_count == 1
    assert any("DATUM A" in item.text for item in data.texts)
    declared = [
        item for item in data.datum_references if item.role == "declaration"
    ]
    referenced = [
        item for item in data.datum_references
        if item.role == "feature_control_reference"
    ]
    assert [item.label for item in declared] == ["A"]
    assert [(item.label, item.modifier) for item in referenced] == [
        ("A", None),
        ("B", "M"),
    ]
    assert all(item.needs_review for item in data.datum_references)


def test_ocr_datum_references_are_structured_but_unverified(tmp_path):
    refs = extract_datum_references(
        [
            TextInfo(
                "POSITION %%v%%p0.005%%vA|B(M)",
                (20, 10),
                confidence=0.58,
            ),
            TextInfo("[A |.001] st te", (8, 146), confidence=0.42),
            TextInfo("DATUM C", (5, 5), confidence=0.92),
            TextInfo("Datums", (30, 5), confidence=0.91),
            TextInfo("PART A", (40, 5), confidence=0.99),
        ],
        source="image_ocr",
    )

    assert [(item.label, item.role, item.modifier) for item in refs] == [
        ("A", "feature_control_reference", None),
        ("B", "feature_control_reference", "M"),
        ("A", "feature_control_reference", None),
        ("C", "declaration", None),
    ]
    assert all(item.needs_review for item in refs)
    assert refs[0].confidence == 0.58
    api_references = image_overlay(
        DrawingData(
            path="datums.png",
            source="image",
            datum_references=refs,
        ),
        [],
    )["datum_references"]
    assert api_references[1]["modifier"] == "M"

    export_path = tmp_path / "datum-export.json"
    to_json(
        str(export_path),
        DrawingData(path="datums.png", datum_references=refs),
        [],
        "default",
    )
    assert json.loads(export_path.read_text(encoding="utf-8"))["datum_references"][3]["label"] == "C"

    report = build_html(
        DrawingData(
            path="datums.png",
            source="image",
            notes=["Image validation: likely_drawing"],
            datum_references=refs,
        ),
        findings=[],
        n_refs=0,
        category="default",
    )
    assert "Datum references" in report
    assert "explicit DXF LEADER" in report


def test_dxf_leader_establishes_reviewable_datum_feature_candidate(tmp_path):
    drawing_path = tmp_path / "leader-datum.dxf"
    document = ezdxf.new("R2010")
    modelspace = document.modelspace()
    circle = modelspace.add_circle((0, 0), 5, dxfattribs={"layer": "FEATURE"})
    frame = modelspace.new_entity(
        "TOLERANCE",
        {
            "content": "%%v%%p0.01%%vA|B(M)",
            "insert": (20, 0),
            "dimstyle": "Standard",
        },
    )
    leader = modelspace.add_leader([(5, 0), (12, 0), (18, 0)])
    leader.dxf.annotation_handle = frame.dxf.handle
    document.saveas(drawing_path)

    data = extract(str(drawing_path), load_config()["outline_layers"])
    references = [
        item for item in data.datum_references
        if item.role == "feature_control_reference"
    ]

    assert [item.label for item in references] == ["A", "B"]
    assert all(item.entity_handle == frame.dxf.handle for item in references)
    assert all(item.leader_handle == leader.dxf.handle for item in references)
    assert all(item.target_entity_handle == circle.dxf.handle for item in references)
    assert all(item.target_entity_type == "CIRCLE" for item in references)
    assert all(item.relationship_status == "explicit_leader_target_candidate" for item in references)
    assert all(item.needs_review for item in references)
    assert references[0].to_dict()["relationship_location"] == (5.0, 0.0)
    report = build_html(data, [], 0, "default")
    assert "explicit leader target candidate" in report
    assert f"LEADER {leader.dxf.handle}" in report
    assert "Engineer verification required" in report


def test_feature_labels_do_not_duplicate_complete_hole_callout_checks():
    data = DrawingData(
        path="annotated-hole-drawing.png",
        source="image",
        texts=[
            TextInfo("Ø.625 CBORE", (50, 5), bbox=(0, 0, 100, 10)),
            TextInfo("X .25 DEEP", (50, 17), bbox=(0, 12, 100, 22)),
            TextInfo("COUNTERBORE", (250, 205), bbox=(200, 200, 300, 210)),
            TextInfo("Ø.507 CSK X 82°", (450, 5), bbox=(400, 0, 500, 10)),
            TextInfo("COUNTERSINK", (650, 205), bbox=(600, 200, 700, 210)),
        ],
    )

    findings = run_rules(data, load_config(), "plate")

    assert not {
        finding.code for finding in findings
        if finding.code in {"R009", "R010", "R012", "R013"}
    }


def test_hole_position_dimension_accepts_shared_coordinate_datum(tmp_path):
    config = load_config()
    paths = []
    for name, with_positions in (("positioned", True), ("unlocated", False)):
        path = tmp_path / f"test-{name}.dxf"
        document = ezdxf.new("R2010")
        modelspace = document.modelspace()
        modelspace.add_circle((25, 30), 5)
        modelspace.add_circle((75, 30), 5)
        if with_positions:
            modelspace.add_linear_dim(
                base=(0, -30), p1=(25, 30), p2=(75, 30)
            ).render()
            modelspace.add_linear_dim(
                base=(-15, 0), p1=(0, 0), p2=(0, 30), angle=90
            ).render()
        document.saveas(path)
        paths.append(Path(path))

    clean = extract(str(paths[0]), config["outline_layers"])
    missing_positions = extract(str(paths[1]), config["outline_layers"])

    assert check_hole_positions(clean, config) == []
    assert any(item.code == "D006" for item in check_hole_positions(missing_positions, config))


def test_history_scores_include_signal_breakdown_and_rank(tmp_path):
    database = HistoryDB(str(tmp_path / "history.db"))
    current = {
        "w": 100,
        "h": 50,
        "units": "mm",
        "circle_layout": [0.5],
        "dimension_patterns": {
            "dimension_types": {"linear": 2},
            "dimension_count": 2,
            "tolerance_count": 1,
        },
    }
    database.con.execute(
        "INSERT INTO drawings VALUES (?, ?, ?, ?)",
        ("close", "bracket", 1, json.dumps(current)),
    )
    farther = {
        **current,
        "circle_layout": [0.7],
        "dimension_patterns": {
            "dimension_types": {"diameter": 2},
            "dimension_count": 2,
            "tolerance_count": 0,
        },
    }
    database.con.execute(
        "INSERT INTO drawings VALUES (?, ?, ?, ?)",
        ("farther", "bracket", 1, json.dumps(farther)),
    )
    database.con.commit()

    matches = database.similar_with_scores("bracket", current, 0.25, 5)

    assert [match["id"] for match in matches] == ["close", "farther"]
    assert matches[0]["score"] == 100
    assert matches[0]["signals"]["size_relative_difference"] == 0
    assert matches[1]["signals"]["circle_layout_difference"] == 0.2
    assert matches[1]["signals"]["dimension_pattern_difference"] > 0
    database.close()


def test_history_import_cannot_replace_an_approved_reference(tmp_path):
    database = HistoryDB(str(tmp_path / "protected-history.db"))
    cfg = load_config()
    original = DrawingData(
        path="original.dxf",
        units="mm",
        bbox=(0, 0, 100, 50),
        circles=[CircleInfo((20, 20), 5)],
    )
    replacement = DrawingData(
        path="replacement.dxf",
        units="mm",
        bbox=(0, 0, 200, 80),
        circles=[CircleInfo((70, 30), 10)],
    )
    database.add("PART-1", "plate", original, cfg=cfg)
    before = database.con.execute(
        "SELECT category, approved, features FROM drawings WHERE id=?",
        ("PART-1",),
    ).fetchone()

    with pytest.raises(ApprovedDrawingExists):
        database.add("PART-1", "shaft", replacement, cfg=cfg)

    after = database.con.execute(
        "SELECT category, approved, features FROM drawings WHERE id=?",
        ("PART-1",),
    ).fetchone()
    assert after == before
    database.close()


def test_revision_history_is_immutable_for_existing_revision_labels(tmp_path):
    database = HistoryDB(str(tmp_path / "revision-protection.db"))
    original = {"title_block": {"revision": "A"}, "dimensions": [10.0]}
    changed = {"title_block": {"revision": "A"}, "dimensions": [11.0]}

    assert database.save_revision("PART-1", "A", original)
    assert not database.save_revision("PART-1", "A", original)
    with pytest.raises(RevisionAlreadyExists, match="existing history was preserved"):
        database.save_revision("PART-1", "A", changed)

    assert database.latest_revision("PART-1") == ("A", original)
    assert database.list_revisions("PART-1") == ["A"]
    database.close()


def test_history_api_reports_duplicate_approved_id_without_replacing(tmp_path):
    document = ezdxf.new("R2010")
    document.modelspace().add_circle((20, 20), 5)
    stream = StringIO()
    document.write(stream)
    app = create_api_app(data_dir=str(tmp_path), dist=tmp_path / "no-frontend")
    form = {"drawing_id": "PART-1", "category": "plate"}
    upload = {"file": ("part.dxf", stream.getvalue().encode("utf-8"))}

    with TestClient(app) as client:
        first = client.post("/api/history", files=upload, data=form)
        duplicate = client.post("/api/history", files=upload, data=form)

    assert first.status_code == 200
    assert duplicate.status_code == 409
    assert duplicate.json()["detail"] == "Approved drawing 'PART-1' already exists."


def test_web_pdf_includes_audit_after_paginated_check_ledger(tmp_path):
    document = ezdxf.new()
    document.modelspace().add_lwpolyline(
        [(0, 0), (100, 0), (100, 50), (0, 50)],
        close=True,
    )
    stream = StringIO()
    document.write(stream)
    app = create_api_app(
        data_dir=str(tmp_path),
        dist=tmp_path / "no-frontend",
    )

    with TestClient(app) as client:
        uploaded = client.post(
            "/api/check",
            files={"file": ("audit.dxf", stream.getvalue().encode("utf-8"))},
            data={"category": "default", "use_history": "false"},
        )
        assert uploaded.status_code == 200
        run_id = uploaded.json()["id"]
        run = client.get(f"/api/runs/{run_id}").json()
        finding = run["findings"][0]

        updated = client.patch(
            f"/api/runs/{run_id}/findings/{finding['finding_id']}",
            json={
                "status": "accepted",
                "reviewer": "Pagination Engineer",
                "note": "Verified from the source drawing.",
            },
        )
        assert updated.status_code == 200
        audit = client.get(f"/api/runs/{run_id}/audit").json()["history"]
        report = client.get(f"/api/runs/{run_id}/report.pdf")
        assert report.status_code == 200

    assert audit[0]["finding_id"] == finding["finding_id"]
    with pymupdf.open(stream=report.content, filetype="pdf") as pdf:
        text = "\n".join(page.get_text() for page in pdf).translate(
            str.maketrans({"ﬁ": "fi", "ﬂ": "fl"})
        )
        assert pdf.page_count > 1

    normalized = " ".join(text.split())
    assert "Review audit history" in normalized
    assert "Pagination Engineer" in normalized
    assert "Verified from the source drawing." in normalized
    pdf_identifier = "".join(character for character in text if character.isalnum())
    expected_identifier = "".join(
        character for character in finding["finding_id"] if character.isalnum()
    )
    assert expected_identifier in pdf_identifier
