"""OCR slips, parser noise, title-block consolidation and the manual drawing confirmation flow."""
import pytest

from drawing_checker.ai.dimension_parser import REVIEW_CONFIDENCE, parse_dimensions
from drawing_checker.ai.ocr_engine import normalize_ocr_text
from drawing_checker.engine import load_config, verify
from drawing_checker.models import DrawingData, TextInfo
from drawing_checker.rules import run_rules

PIL = pytest.importorskip("PIL.Image")


#  OCR normalisation
def test_normalize_fixes_b_for_diameter_and_dash_for_point_but_not_real_text():
    assert normalize_ocr_text("B.406") == "Ø.406"
    assert normalize_ocr_text("-250-20 UNC-2B") == ".250-20 UNC-2B"
    assert normalize_ocr_text("B20") == "B20"                  # could be a real code: leave it
    assert normalize_ocr_text("-10") == "-10"                  # a negative number is untouched
    assert normalize_ocr_text("10-12 holes") == "10-12 holes"


#  parser noise
def texts(*items):
    return [TextInfo(t, (0, i * 20), confidence=c, bbox=(0, i * 20, 60, i * 20 + 10))
            for i, (t, c) in enumerate(items)]


def test_thread_size_is_not_a_dimension_but_real_tolerances_are():
    values = [p.raw_text for p in parse_dimensions(texts(("6312-18", 0.9), ("50 -0.1", 0.9), ("1.750 -.005", 0.9)))]
    assert "6312-18" not in values and any(v.startswith("50") for v in values) and any(v.startswith("1.750") for v in values)


def test_lookalike_values_are_sent_to_review_only_when_the_drawing_uses_leading_dot_diameters():
    styled = texts(("Ø.406", 0.9), ("Ø.375", 0.9), ("6.281", 0.9), ("2.125", 0.9))
    by_raw = {p.raw_text: p for p in parse_dimensions(styled)}
    assert by_raw["6.281"].confidence < REVIEW_CONFIDENCE and by_raw["2.125"].confidence < REVIEW_CONFIDENCE
    assert by_raw["Ø.406"].confidence == 0.9
    plain = {p.raw_text: p for p in parse_dimensions(texts(("Ø20", 0.9), ("6.281", 0.9)))}
    assert plain["6.281"].confidence == 0.9                      # no evidence of the leading-dot style


#  title block consolidation
def rule_codes(texts_, source, title_block=None):
    data = DrawingData(path="x", source=source, texts=texts_)
    data.title_block = title_block or {}
    return [f.code for f in run_rules(data, load_config(), "default")]


def test_raster_without_any_title_block_gets_one_warning_not_four_errors():
    codes = rule_codes([TextInfo("Ø.406", (0, 0))], "image")
    assert codes.count("R011") == 1 and "R001" not in codes


def test_partial_title_block_still_reports_each_missing_field_and_cad_is_unchanged():
    assert rule_codes([], "image", {"material": "Steel"}).count("R001") == 3
    assert rule_codes([], "dxf").count("R001") == 4 and "R011" not in rule_codes([], "dxf")


#  manual confirmation
WEAK_OCR = [TextInfo("Ø20", (30, 40), confidence=0.9, bbox=(30, 40, 70, 55)),
            TextInfo("50", (30, 80), confidence=0.9, bbox=(30, 80, 50, 95))]


@pytest.fixture()
def weak_image(tmp_path, monkeypatch):
    path = tmp_path / "numbers.png"
    PIL.new("RGB", (240, 120), "white").save(path)
    monkeypatch.setattr("drawing_checker.pdf_input.recognize_text", lambda image: list(WEAK_OCR))
    return path


def test_unconfirmed_image_is_held_back_and_confirmed_image_runs_with_an_audit_finding(weak_image):
    _, held, _ = verify(str(weak_image), "default", load_config())
    assert {f.code for f in held} == {"IMG001"}
    data, findings, _ = verify(str(weak_image), "default", load_config(), confirmed_by="A. Engineer")
    codes = {f.code for f in findings}
    assert "IMG001" not in codes and "AI001" in codes and "IMG002" in codes
    assert "A. Engineer confirmed" in next(f.message for f in findings if f.code == "IMG002")
    assert data.texts and any("Manually confirmed" in n for n in data.notes)


def test_manual_confirmation_is_refused_for_the_cad_inspection_workflow(weak_image):
    with pytest.raises(ValueError):
        verify(str(weak_image), "default", load_config(), image_kind="cad_inspection", confirmed_by="A")


#  API endpoint
def test_confirm_drawing_endpoint(tmp_path, weak_image):
    pytest.importorskip("fastapi"); pytest.importorskip("httpx"); pytest.importorskip("multipart")
    from fastapi.testclient import TestClient
    from drawing_checker.api import create_api_app
    client = TestClient(create_api_app(str(tmp_path / "data"), dist=tmp_path / "none"))
    with open(weak_image, "rb") as handle:
        run_id = client.post("/api/check", files={"file": ("numbers.png", handle.read())},
                             data={"category": "default"}).json()["id"]
    held = client.get(f"/api/runs/{run_id}").json()
    assert held["validation"]["status"] == "needs_review" and held["counts"]["total"] == 1

    url = f"/api/runs/{run_id}/confirm-drawing"
    assert client.post(url, json={"engineer": "  "}).status_code == 400          # a name is required
    assert client.post("/api/runs/999/confirm-drawing", json={"engineer": "A"}).status_code == 404
    reply = client.post(url, json={"engineer": "A. Engineer"})
    assert reply.status_code == 200 and reply.json()["validation"] == "likely_drawing"

    run = client.get(f"/api/runs/{run_id}").json()
    codes = {f["code"] for f in run["findings"]}
    assert "IMG002" in codes and "IMG001" not in codes and run["image"]["dimensions"]
    assert client.post(url, json={"engineer": "B"}).status_code == 409            # already confirmed
    assert client.post(f"/api/runs/{run_id}/signoff", json={"engineer": "A"}).status_code == 400  # errors open


def test_confirm_drawing_is_not_available_for_cad_inspection_runs(tmp_path, weak_image):
    pytest.importorskip("fastapi"); pytest.importorskip("httpx"); pytest.importorskip("multipart")
    from fastapi.testclient import TestClient
    from drawing_checker.api import create_api_app
    client = TestClient(create_api_app(str(tmp_path / "data"), dist=tmp_path / "none"))
    with open(weak_image, "rb") as handle:
        run_id = client.post("/api/check", files={"file": ("cad.png", handle.read())},
                             data={"category": "default", "image_kind": "cad_inspection"}).json()["id"]
    assert client.post(f"/api/runs/{run_id}/confirm-drawing", json={"engineer": "A"}).status_code == 409
