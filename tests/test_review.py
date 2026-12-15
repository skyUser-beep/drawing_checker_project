"""Persistence tests for review workflows and additive database migrations."""

import json
import sqlite3

import pytest

from drawing_checker.review import ReviewStore


def test_existing_review_database_is_backed_up_before_image_kind_migration(
    tmp_path,
):
    """Legacy runs remain readable and the migration preserves a verified backup."""
    database = tmp_path / "reviews.db"
    with sqlite3.connect(database) as connection:
        connection.execute(
            "CREATE TABLE runs (id INTEGER PRIMARY KEY AUTOINCREMENT, "
            "filename TEXT, category TEXT, created REAL, findings TEXT, "
            "source TEXT, signoff TEXT, signed_at REAL)"
        )
        connection.execute(
            "INSERT INTO runs (filename, category, findings) VALUES (?, ?, ?)",
            ("legacy.dxf", "default", json.dumps([])),
        )
        connection.execute(
            "CREATE TABLE decisions (drawing TEXT, fkey TEXT, status TEXT, "
            "note TEXT, reviewer TEXT, at REAL, PRIMARY KEY(drawing, fkey))"
        )

    store = ReviewStore(str(database))
    legacy = store.get_run(1)
    backup = next(tmp_path.glob("reviews.db.phase1-pre-migration.*.bak"))

    with sqlite3.connect(backup) as connection:
        assert connection.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        assert "image_kind" not in {
            row[1] for row in connection.execute("PRAGMA table_info(runs)")
        }
    assert legacy["filename"] == "legacy.dxf"
    assert legacy["image_kind"] == "drawing"

    run_id = store.save_run(
        "cad.png",
        "default",
        [],
        source="cad.png",
        image_kind="cad_inspection",
    )
    with pytest.raises(ValueError, match="dedicated manual review workflow"):
        store.sign_off(run_id, "A. Engineer")
