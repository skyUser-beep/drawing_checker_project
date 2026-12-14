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
