"""HTTP tests for the JSON API used by the React frontend."""
import shutil

import pytest

pytest.importorskip("fastapi")
pytest.importorskip("httpx")
pytest.importorskip("multipart")
from fastapi.testclient import TestClient

from drawing_checker.api import create_api_app
from drawing_checker.sample import make_sample


@pytest.fixture()
def client(tmp_path):
    return TestClient(create_api_app(str(tmp_path / "data"), dist=tmp_path / "no-dist"))


def upload(client, path, category="bracket", **extra):
    with open(path, "rb") as handle:
        return client.post("/api/check", files={"file": (path.name, handle.read())},
                           data={"category": category, **extra})


def test_meta_and_unbuilt_frontend_message(client):
    meta = client.get("/api/meta").json()
    assert {c["id"] for c in meta["categories"]} >= {"bracket", "plate", "default"} and ".png" in meta["accept"]
    assert "not built" in client.get("/").json()["message"]


def test_dxf_run_review_and_signoff_flow(client, tmp_path):
    drawing = tmp_path / "bad.dxf"
    make_sample(str(drawing), good=False)
    run_id = upload(client, drawing).json()["id"]
    run = client.get(f"/api/runs/{run_id}").json()
    assert run["preview"]["type"] == "svg" and "<svg" in run["preview"]["content"]
    assert run["counts"]["errors"] >= 3 and run["title_block"]["scale"]
    # sign-off is blocked while errors are open
    assert client.post(f"/api/runs/{run_id}/signoff", json={"engineer": "A"}).status_code == 400
    for index, finding in enumerate(run["findings"]):
        if finding["severity"] == "ERROR":
            reply = client.patch(f"/api/runs/{run_id}/findings/{index}", json={"status": "corrected", "note": "fixed"})
            assert reply.status_code == 200 and reply.json()["finding"]["status"] == "corrected"
    assert client.get(f"/api/runs/{run_id}").json()["counts"]["errors"] == 0
    assert client.post(f"/api/runs/{run_id}/signoff", json={"engineer": "A. Engineer"}).status_code == 200
    assert client.get(f"/api/runs/{run_id}").json()["signoff"] == "A. Engineer"
    assert client.get("/api/runs").json()[0]["signoff"] == "A. Engineer"
    assert client.patch(f"/api/runs/{run_id}/findings/999", json={"status": "accepted"}).status_code == 400
    assert client.patch(f"/api/runs/{run_id}/findings/0", json={"status": "nonsense"}).status_code == 400


def test_delete_run_removes_upload(client, tmp_path):
    drawing = tmp_path / "a.dxf"
    make_sample(str(drawing), good=True)
    run_id = upload(client, drawing).json()["id"]
    assert client.delete(f"/api/runs/{run_id}").status_code == 200
    assert client.get(f"/api/runs/{run_id}").status_code == 404
    assert client.delete(f"/api/runs/{run_id}").status_code == 404


def test_rejects_bad_uploads(client, tmp_path):
    bad = tmp_path / "notes.txt"
    bad.write_text("hello")
    assert upload(client, bad).status_code == 400
    drawing = tmp_path / "a.dxf"
    make_sample(str(drawing), good=True)
    assert upload(client, drawing, category="spaceship").status_code == 400
    assert client.get("/api/runs/12345").status_code == 404


def test_cad_inspection_upload_persists_manual_review_workflow(client, tmp_path):
    """The API stores CAD inspection kind and blocks conventional drawing sign-off."""
    Image = pytest.importorskip("PIL.Image")
    image = tmp_path / "inspection.png"
    Image.new("RGB", (240, 120), "gray").save(image)

    run_id = upload(
        client,
        image,
        image_kind="cad_inspection",
    ).json()["id"]
    run = client.get(f"/api/runs/{run_id}").json()

    assert run["image_kind"] == "cad_inspection"
    assert run["validation"]["status"] == "cad_inspection"
    assert [finding["code"] for finding in run["findings"]] == ["CAD001"]
    assert run["image"]["ocr_text"] == []
    assert run["image"]["dimensions"] == []
    assert client.get("/api/runs").json()[0]["image_kind"] == "cad_inspection"
    assert client.post(
        f"/api/runs/{run_id}/signoff",
        json={"engineer": "A. Engineer"},
    ).status_code == 409


def test_history_crud(client, tmp_path):
    drawing = tmp_path / "ref.dxf"
    make_sample(str(drawing), good=True)
    with open(drawing, "rb") as handle:
        reply = client.post("/api/history", files={"file": ("ref.dxf", handle.read())},
                            data={"drawing_id": "BRK-9", "category": "bracket"})
    assert reply.status_code == 200
    assert [d["id"] for d in client.get("/api/history").json()] == ["BRK-9"]
    assert client.delete("/api/history/BRK-9").status_code == 200
    assert client.get("/api/history").json() == []
    assert client.delete("/api/history/BRK-9").status_code == 404


def test_spa_fallback_when_frontend_is_built(tmp_path):
    dist = tmp_path / "dist"
    (dist / "assets").mkdir(parents=True)
    (dist / "index.html").write_text("<div id=root>spa</div>")
    (dist / "assets" / "app.js").write_text("console.log(1)")
    c = TestClient(create_api_app(str(tmp_path / "data"), dist=dist))
    assert "spa" in c.get("/runs/3").text                 # client-side route -> index.html
    assert c.get("/assets/app.js").status_code == 200
    assert c.get("/api/nope").status_code == 404          # API 404s stay JSON, not index.html
    assert "root:" not in c.get("/../../etc/passwd").text


@pytest.mark.skipif(not shutil.which("tesseract"), reason="Tesseract not installed")
def test_image_run_exposes_overlay_and_validation(client):
    from pathlib import Path
    image = Path(__file__).resolve().parent.parent / "benchmarks" / "reference_drawings" / "img3_holes.png"
    if not image.exists():
        pytest.skip("reference drawing missing")
    run_id = upload(client, image, category="plate").json()["id"]
    run = client.get(f"/api/runs/{run_id}").json()
    assert run["preview"]["type"] == "image" and run["validation"]["status"] == "likely_drawing"
    assert run["image"]["width"] == 1000 and run["image"]["ocr_text"] and run["image"]["dimensions"]
    assert client.post(f"/api/runs/{run_id}/signoff", json={"engineer": "A"}).status_code == 400  # open errors
