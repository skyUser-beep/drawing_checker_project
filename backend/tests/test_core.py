import ezdxf
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from drawing_checker.auth import add_auth
from drawing_checker.engine import load_config
from drawing_checker.extractor import extract
from drawing_checker.geometry import run_geometry
from drawing_checker.sample import make_sample


def codes(path):
    return {f.code for f in run_geometry(extract(str(path)), load_config(), "bracket")}


def test_good_sample_has_no_false_polyline_findings(tmp_path):
    path = tmp_path / "good.dxf"
    make_sample(str(path), good=True)
    assert not codes(path) & {"G004", "G018", "G021", "G026", "G030", "G038", "D006"}


def test_bad_sample_is_still_caught(tmp_path):
    path = tmp_path / "bad.dxf"
    make_sample(str(path))
    assert {"G001", "G002"} <= codes(path)


def test_real_self_intersection_is_still_caught(tmp_path):
    doc = ezdxf.new()
    doc.modelspace().add_lwpolyline(
        [(0, 0), (10, 10), (10, 0), (0, 10), (0, 0)], dxfattribs={"layer": "OUTLINE"})
    doc.saveas(tmp_path / "bow.dxf")
    assert "G026" in codes(tmp_path / "bow.dxf")


@pytest.mark.parametrize("auth,status", [(None, 401), (("engineer", "x"), 401), (("engineer", "s3cret"), 200)])
def test_password(monkeypatch, auth, status):
    monkeypatch.setenv("DC_PASSWORD", "s3cret")
    app = FastAPI()
    add_auth(app)
    app.get("/")(lambda: "ok")
    assert TestClient(app).get("/", auth=auth).status_code == status
