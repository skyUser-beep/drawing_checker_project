"""HTTP-level tests for upload, report review, sign-off, and history routes."""
import pytest
pytest.importorskip("fastapi"); pytest.importorskip("httpx"); pytest.importorskip("multipart")
from fastapi.testclient import TestClient
from drawing_checker.webapp import create_app
from drawing_checker.sample import make_sample


def test_web_flow(tmp_path):
    """A run can be uploaded, reviewed, signed, and listed through the app."""
    app = create_app(str(tmp_path / "data"))
    c = TestClient(app)
    assert c.get("/").status_code == 200
    p = tmp_path / "bad.dxf"; make_sample(str(p), good=False)
    r = c.post("/check", files={"file": ("bad.dxf", p.read_bytes())}, data={"category": "bracket"},
               follow_redirects=False)
    assert r.status_code == 303
    run = r.headers["location"]
    page = c.get(run)
    assert page.status_code == 200 and "Sign off" in page.text and "Missing hole specification" in page.text
    rid = int(run.rsplit("/", 1)[1])
    j = c.get(f"/api/run/{rid}").json()
    # sign-off must be blocked while errors are open
    assert c.post(f"/api/run/{rid}/signoff", json={"engineer": "A"}).status_code == 400
    for i, f in enumerate(j["findings"]):
        if f["severity"] == "ERROR":
            assert c.post(f"/api/run/{rid}/finding/{i}", json={"status": "corrected"}).status_code == 200
    assert c.post(f"/api/run/{rid}/signoff", json={"engineer": "A. Engineer"}).status_code == 200
    assert "Signed off by A. Engineer" in c.get(run).text
    assert c.get("/runs").status_code == 200 and c.get("/history").status_code == 200
    bad = c.post("/check", files={"file": ("x.txt", b"hi")}, data={"category": "plate"})
    assert bad.status_code == 400


def test_web_history_upload(tmp_path):
    """Approved DXF uploads are extracted and persisted in drawing history."""
    c = TestClient(create_app(str(tmp_path / "d")))
    p = tmp_path / "a.dxf"; make_sample(str(p), good=True)
    r = c.post("/history/add", files={"file": ("a.dxf", p.read_bytes())},
               data={"drawing_id": "BRK-9", "category": "bracket"}, follow_redirects=False)
    assert r.status_code == 303 and "BRK-9" in c.get("/history").text


def test_web_uncertain_image_shows_screening_only_and_blocks_signoff(
    tmp_path, monkeypatch
):
    """Uncertain image uploads show only the manual-review result."""
    Image = pytest.importorskip("PIL.Image")
    image = Image.new("RGB", (240, 120), "white")
    image_path = tmp_path / "ordinary.png"
    image.save(image_path)
    monkeypatch.setattr(
        "drawing_checker.pdf_input.recognize_text",
        lambda image: [],
    )
    monkeypatch.setattr(
        "drawing_checker.pdf_input.analyze_image",
        lambda image: {},
    )

    c = TestClient(create_app(str(tmp_path / "screening-data")))
    response = c.post(
        "/check",
        files={"file": ("ordinary.png", image_path.read_bytes())},
        data={"category": "default"},
        follow_redirects=False,
    )

    assert response.status_code == 303
    report = c.get(response.headers["location"])
    assert report.status_code == 200
    assert "No drawing checks were run." in report.text
    assert "Dimension candidates" not in report.text
    run_id = int(response.headers["location"].rsplit("/", 1)[1])
    assert c.post(
        f"/api/run/{run_id}/signoff",
        json={"engineer": "A. Engineer"},
    ).status_code == 409


def test_classic_web_cad_inspection_upload_renders_manual_review(tmp_path):
    """The classic web UI keeps CAD screenshots out of 2D drawing checks."""
    Image = pytest.importorskip("PIL.Image")
    image = tmp_path / "inspection.png"
    Image.new("RGB", (240, 120), "gray").save(image)
    c = TestClient(create_app(str(tmp_path / "cad-web-data")))

    response = c.post(
        "/check",
        files={"file": ("inspection.png", image.read_bytes())},
        data={"category": "default", "image_kind": "cad_inspection"},
        follow_redirects=False,
    )

    assert response.status_code == 303
    report = c.get(response.headers["location"])
    assert "CAD inspection review" in report.text
    assert "No 2D drawing checks were run." in report.text
    assert "Title block" not in report.text
    assert "Dimension candidates" not in report.text
    assert c.get("/runs").status_code == 200
    assert "Image workflow" in c.get("/runs").text
    run_id = int(response.headers["location"].rsplit("/", 1)[1])
    assert c.post(
        f"/api/run/{run_id}/signoff",
        json={"engineer": "A. Engineer"},
    ).status_code == 409
