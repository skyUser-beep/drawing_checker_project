import json
from pathlib import Path

from fastapi.testclient import TestClient

from drawing_checker import api as api_module
from drawing_checker.check_outcomes import collect_check_outcomes
from drawing_checker.engine import load_config, verify
from drawing_checker.models import DrawingData, PolylineInfo, TextInfo


def collect(data, cfg, category="bracket"):
    with collect_check_outcomes() as collector:
        _, findings, _ = verify(data.path, category=category, cfg=cfg, data=data)
    return collector.build(data, findings, cfg, category)


def outcome(ledger, code):
    return next(check for check in ledger["checks"] if check["code"] == code)


def test_ledger_distinguishes_pass_fail_and_not_applicable():
    cfg = load_config()
    data = DrawingData(path="units.dxf", units="mm")

    ledger = collect(data, cfg)

    assert outcome(ledger, "R002")["status"] == "passed"
    assert outcome(ledger, "G001")["status"] == "not_applicable"
    assert outcome(ledger, "G001")["finding_count"] == 0
    assert ledger["summary"]["total"] == len(ledger["checks"])
    assert sum(ledger["summary"][key] for key in (
        "passed", "failed", "not_applicable", "skipped", "unsupported",
    )) == ledger["summary"]["total"]

    failed = collect(DrawingData(path="unitless.dxf"), cfg)
    unit_check = outcome(failed, "R002")
    assert unit_check["status"] == "failed"
    assert unit_check["finding_count"] == 1


def test_ledger_never_passes_rules_behind_image_screening_gate():
    cfg = load_config()
    data = DrawingData(
        path="screened.png",
        source="image",
        image_kind="drawing",
        notes=["Image validation: needs_review low confidence"],
    )

    ledger = collect(data, cfg)

    assert outcome(ledger, "R002")["status"] == "skipped"
    assert outcome(ledger, "G001")["status"] == "skipped"
    assert ledger["summary"]["skipped"] > 0


def test_image_overlap_rule_is_skipped_when_ocr_boxes_are_available():
    cfg = load_config()
    data = DrawingData(
        path="screened.png",
        source="image",
        image_kind="drawing",
        notes=["Image validation: likely_drawing"],
        texts=[
            TextInfo("one", (1, 1), bbox=(0, 0, 10, 10)),
            TextInfo("two", (2, 2), bbox=(2, 2, 8, 8)),
        ],
    )

    ledger = collect(data, cfg)

    assert outcome(ledger, "G017")["status"] == "skipped"
    assert outcome(ledger, "G017")["finding_count"] == 0


def test_ledger_marks_curved_polyline_checks_unsupported():
    cfg = load_config()
    data = DrawingData(
        path="curved.dxf",
        polylines=[PolylineInfo(
            vertices=[(0, 0), (1, 0), (1, 1), (0, 1)],
            closed=True,
            bulges=[0.5, 0.0, 0.0, 0.0],
            layer="OUTLINE",
        )],
    )

    ledger = collect(data, cfg)

    check = outcome(ledger, "G026")
    assert check["status"] == "unsupported"
    assert check["finding_count"] == 0
    assert "curved polyline" in check["reason"]


def test_g025_extraction_outcome_tracks_skipped_dimensions():
    cfg = load_config()
    clean = collect(DrawingData(path="clean.dxf"), cfg)
    incomplete = collect(DrawingData(
        path="incomplete.dxf",
        notes=["Skipped DIMENSION: unsupported entity data"],
    ), cfg)

    assert outcome(clean, "G025")["status"] == "passed"
    assert outcome(incomplete, "G025")["status"] == "failed"
    assert outcome(incomplete, "G025")["finding_count"] == 1


def test_skipped_dimension_entities_make_dependent_checks_unsupported():
    cfg = load_config()
    data = DrawingData(
        path="partial.dxf",
        bbox=(0, 0, 10, 10),
        circles=[],
        notes=["Skipped DIMENSION: unsupported entity data"],
    )

    ledger = collect(data, cfg)

    assert outcome(ledger, "G002")["status"] == "unsupported"
    assert outcome(ledger, "D001")["status"] == "unsupported"
    assert outcome(ledger, "T002")["status"] == "unsupported"
    assert outcome(ledger, "G025")["status"] == "failed"


def test_api_detail_ledger_is_additive_and_older_cache_is_unavailable(tmp_path):
    app = api_module.create_api_app(data_dir=str(tmp_path), dist=Path("frontend/dist"))
    fixture = Path("benchmarks/dxf_suite/clean.dxf").read_bytes()

    with TestClient(app) as client:
        response = client.post(
            "/api/check",
            files={"file": ("clean.dxf", fixture, "application/dxf")},
            data={"category": "bracket", "use_history": "false"},
        )
        assert response.status_code == 200
        upload_result = response.json()
        assert set(upload_result) == {"id", "image_kind"}
        run_id = upload_result["id"]

        detail_response = client.get(f"/api/runs/{run_id}")
        assert detail_response.status_code == 200
        detail = detail_response.json()
        assert {"id", "findings", "counts", "preview", "title_block"} <= set(detail)
        assert detail["check_outcomes"]["schema_version"] == 1
        assert outcome(detail["check_outcomes"], "R002")["status"] == "passed"

        cache_path = tmp_path / "previews" / f"{run_id}.json"
        cache = json.loads(cache_path.read_text(encoding="utf-8"))
        cache.pop("check_outcomes")
        cache_path.write_text(json.dumps(cache), encoding="utf-8")
        older_detail = client.get(f"/api/runs/{run_id}").json()
        assert older_detail["check_outcomes"] is None

        pdf = client.get(f"/api/runs/{run_id}/report.pdf")
        assert pdf.status_code == 200
        assert pdf.headers["content-type"] == "application/pdf"
        assert pdf.content.startswith(b"%PDF-")


def test_api_confirmed_image_replaces_skipped_ledger_with_run_outcomes(tmp_path, monkeypatch):
    cfg = load_config()
    engine_verify = verify

    def fake_verify(path, category="default", config=None, db_path=None, **kwargs):
        engineer = kwargs.get("confirmed_by")
        notes = [
            "Image validation: likely_drawing" if engineer
            else "Image validation: needs_review",
        ]
        if engineer:
            notes.append(
                f"Manually confirmed as an engineering drawing by {engineer}. "
                "Automatic screening was bypassed"
            )
        data = DrawingData(
            path=path,
            source="image",
            image_kind=kwargs.get("image_kind", "drawing"),
            units="mm",
            notes=notes,
        )
        return engine_verify(
            path,
            category=category,
            cfg=config or cfg,
            db_path=db_path,
            data=data,
            image_kind=kwargs.get("image_kind", "drawing"),
            confirmed_by=engineer,
        )

    monkeypatch.setattr(api_module, "verify", fake_verify)
    app = api_module.create_api_app(data_dir=str(tmp_path), dist=Path("frontend/dist"))

    with TestClient(app) as client:
        created = client.post(
            "/api/check",
            files={"file": ("scan.png", b"test image bytes", "image/png")},
            data={"category": "bracket", "use_history": "false"},
        )
        assert created.status_code == 200
        run_id = created.json()["id"]
        before = client.get(f"/api/runs/{run_id}").json()["check_outcomes"]
        assert outcome(before, "R002")["status"] == "skipped"

        confirmed = client.post(
            f"/api/runs/{run_id}/confirm-drawing",
            json={"engineer": "Test Engineer"},
        )
        assert confirmed.status_code == 200
        after = client.get(f"/api/runs/{run_id}").json()["check_outcomes"]
        assert outcome(after, "R002")["status"] == "passed"
        assert outcome(after, "G001")["status"] == "not_applicable"


def test_malformed_dxf_keeps_existing_api_error_behavior(tmp_path):
    app = api_module.create_api_app(data_dir=str(tmp_path), dist=Path("frontend/dist"))

    with TestClient(app) as client:
        response = client.post(
            "/api/check",
            files={"file": ("broken.dxf", b"not a DXF document", "application/dxf")},
            data={"category": "bracket", "use_history": "false"},
        )
        assert response.status_code == 400
        assert client.get("/api/runs").json() == []
