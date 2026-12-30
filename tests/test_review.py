
import pytest

from drawing_checker.models import Finding
from drawing_checker.review import ReviewStore


@pytest.fixture
def store(tmp_path):
    db_path = tmp_path / "reviews.db"
    db = ReviewStore(str(db_path))
    yield db
    db.con.close()


def make_finding(status="open"):
    return Finding(
        severity="WARNING",
        code="H005",
        title="Unusual dimension",
        message="Dimension differs from approved references.",
        status=status,
    )


def test_save_and_get_run(store):
    finding = make_finding()

    run_id = store.save_run(
        "sample.dxf",
        "mechanical",
        [finding],
        source="sample.dxf",
    )

    run = store.get_run(run_id)

    assert run is not None
    assert run["filename"] == "sample.dxf"
    assert run["findings"][0]["code"] == "H005"
    assert run["findings"][0]["status"] == "open"


def test_update_finding_status_and_note(store):
    run_id = store.save_run(
        "sample.dxf",
        "mechanical",
        [make_finding()],
    )

    store.update_finding(
        run_id,
        0,
        "accepted",
        "Verified by engineer.",
    )

    finding = store.get_run(run_id)["findings"][0]

    assert finding["status"] == "accepted"
    assert finding["note"] == "Verified by engineer."


def test_update_finding_rejects_invalid_status(store):
    run_id = store.save_run(
        "sample.dxf",
        "mechanical",
        [make_finding()],
    )

    with pytest.raises(ValueError):
        store.update_finding(run_id, 0, "invalid_status")


def test_sign_off_requires_all_findings_reviewed(store):
    run_id = store.save_run(
        "sample.dxf",
        "mechanical",
        [make_finding()],
    )

    with pytest.raises(ValueError, match="remain unreviewed"):
        store.sign_off(run_id, "Engineer")


def test_sign_off_succeeds_after_review(store):
    run_id = store.save_run(
        "sample.dxf",
        "mechanical",
        [make_finding()],
    )

    store.update_finding(run_id, 0, "accepted")

    store.sign_off(run_id, "Engineer")

    run = store.get_run(run_id)

    assert run["signoff"] == "Engineer"
    assert run["signed_at"] is not None

def test_finding_gets_unique_stable_id():
    first = make_finding()
    second = make_finding()

    assert first.finding_id
    assert first.finding_id != second.finding_id


def test_finding_id_survives_serialization():
    finding = make_finding()

    saved = finding.to_dict()

    assert saved["finding_id"] == finding.finding_id

def test_update_finding_by_stable_id(store):
    run_id = store.save_run(
        "sample.dxf",
        "mechanical",
        [make_finding()],
    )

    run = store.get_run(run_id)
    finding_id = run["findings"][0]["finding_id"]

    store.update_finding(run_id, finding_id, "accepted", "Checked.")

    updated = store.get_run(run_id)["findings"][0]

    assert updated["status"] == "accepted"
    assert updated["note"] == "Checked."
    assert updated["finding_id"] == finding_id


def test_old_finding_gets_id_when_loaded(store):
    run_id = store.save_run(
        "sample.dxf",
        "mechanical",
        [make_finding()],
    )

    # Simulate a legacy database record without finding_id.
    raw = store.con.execute(
        "SELECT findings FROM runs WHERE id=?",
        (run_id,),
    ).fetchone()[0]

    import json
    findings = json.loads(raw)
    findings[0].pop("finding_id")
    store.con.execute(
        "UPDATE runs SET findings=? WHERE id=?",
        (json.dumps(findings), run_id),
    )
    store.con.commit()

    first_load = store.get_run(run_id)
    generated_id = first_load["findings"][0]["finding_id"]

    second_load = store.get_run(run_id)

    assert generated_id
    assert second_load["findings"][0]["finding_id"] == generated_id


def test_update_finding_rejects_unknown_id(store):
    run_id = store.save_run(
        "sample.dxf",
        "mechanical",
        [make_finding()],
    )

    with pytest.raises(ValueError, match="Finding ID"):
        store.update_finding(run_id, "unknown-id", "accepted")


import pytest

from drawing_checker.models import Finding
from drawing_checker.review import ReviewStore


@pytest.fixture
def store(tmp_path):
    db_path = tmp_path / "reviews.db"
    db = ReviewStore(str(db_path))
    yield db
    db.con.close()


def make_finding(status="open"):
    return Finding(
        severity="WARNING",
        code="H005",
        title="Unusual dimension",
        message="Dimension differs from approved references.",
        status=status,
    )


def test_save_and_get_run(store):
    finding = make_finding()

    run_id = store.save_run(
        "sample.dxf",
        "mechanical",
        [finding],
        source="sample.dxf",
    )

    run = store.get_run(run_id)

    assert run is not None
    assert run["filename"] == "sample.dxf"
    assert run["findings"][0]["code"] == "H005"
    assert run["findings"][0]["status"] == "open"


def test_update_finding_status_and_note(store):
    run_id = store.save_run(
        "sample.dxf",
        "mechanical",
        [make_finding()],
    )

    store.update_finding(
        run_id,
        0,
        "accepted",
        "Verified by engineer.",
    )

    finding = store.get_run(run_id)["findings"][0]

    assert finding["status"] == "accepted"
    assert finding["note"] == "Verified by engineer."


def test_update_finding_rejects_invalid_status(store):
    run_id = store.save_run(
        "sample.dxf",
        "mechanical",
        [make_finding()],
    )

    with pytest.raises(ValueError):
        store.update_finding(run_id, 0, "invalid_status")


def test_sign_off_requires_all_findings_reviewed(store):
    run_id = store.save_run(
        "sample.dxf",
        "mechanical",
        [make_finding()],
    )

    with pytest.raises(ValueError, match="remain unreviewed"):
        store.sign_off(run_id, "Engineer")


def test_sign_off_succeeds_after_review(store):
    run_id = store.save_run(
        "sample.dxf",
        "mechanical",
        [make_finding()],
    )

    store.update_finding(run_id, 0, "accepted")

    store.sign_off(run_id, "Engineer")

    run = store.get_run(run_id)

    assert run["signoff"] == "Engineer"
    assert run["signed_at"] is not None

def test_finding_gets_unique_stable_id():
    first = make_finding()
    second = make_finding()

    assert first.finding_id
    assert first.finding_id != second.finding_id


def test_finding_id_survives_serialization():
    finding = make_finding()

    saved = finding.to_dict()

    assert saved["finding_id"] == finding.finding_id

def test_update_finding_by_stable_id(store):
    run_id = store.save_run(
        "sample.dxf",
        "mechanical",
        [make_finding()],
    )

    run = store.get_run(run_id)
    finding_id = run["findings"][0]["finding_id"]

    store.update_finding(run_id, finding_id, "accepted", "Checked.")

    updated = store.get_run(run_id)["findings"][0]

    assert updated["status"] == "accepted"
    assert updated["note"] == "Checked."
    assert updated["finding_id"] == finding_id


def test_old_finding_gets_id_when_loaded(store):
    run_id = store.save_run(
        "sample.dxf",
        "mechanical",
        [make_finding()],
    )

    # Simulate a legacy database record without finding_id.
    raw = store.con.execute(
        "SELECT findings FROM runs WHERE id=?",
        (run_id,),
    ).fetchone()[0]

    import json
    findings = json.loads(raw)
    findings[0].pop("finding_id")
    store.con.execute(
        "UPDATE runs SET findings=? WHERE id=?",
        (json.dumps(findings), run_id),
    )
    store.con.commit()

    first_load = store.get_run(run_id)
    generated_id = first_load["findings"][0]["finding_id"]

    second_load = store.get_run(run_id)

def test_audit_record_created_when_finding_updated(store):
    run_id = store.save_run(
        "sample.dxf",
        "mechanical",
        [make_finding()],
    )

    finding_id = store.get_run(run_id)["findings"][0]["finding_id"]

    store.update_finding(
        run_id,
        finding_id,
        "accepted",
        "Verified.",
        reviewer="Engineer A",
    )

    history = store.get_audit_history(run_id)

    assert len(history) == 1
    assert history[0]["finding_id"] == finding_id
    assert history[0]["previous_status"] == "open"
    assert history[0]["new_status"] == "accepted"
    assert history[0]["reviewer"] == "Engineer A"
    assert history[0]["note"] == "Verified."
    assert history[0]["changed_at"] > 0


def test_audit_records_multiple_status_changes(store):
    run_id = store.save_run(
        "sample.dxf",
        "mechanical",
        [make_finding()],
    )

    finding_id = store.get_run(run_id)["findings"][0]["finding_id"]

    store.update_finding(run_id, finding_id, "accepted")
    store.update_finding(run_id, finding_id, "open")
    store.update_finding(run_id, finding_id, "rejected")

    history = store.get_audit_history(run_id)

    assert len(history) == 3

    assert [
        (item["previous_status"], item["new_status"])
        for item in history
    ] == [
        ("open", "accepted"),
        ("accepted", "open"),
        ("open", "rejected"),
    ]


def test_audit_history_is_empty_for_new_run(store):
    run_id = store.save_run(
        "sample.dxf",
        "mechanical",
        [make_finding()],
    )

    assert store.get_audit_history(run_id) == []


def test_delete_run_also_deletes_audit_history(store):
    run_id = store.save_run(
        "sample.dxf",
        "mechanical",
        [make_finding()],
        source="sample.dxf",
    )

    finding_id = store.get_run(run_id)["findings"][0]["finding_id"]

    store.update_finding(run_id, finding_id, "accepted")

    assert len(store.get_audit_history(run_id)) == 1

    store.delete_run(run_id)

    assert store.get_audit_history(run_id) == []
    