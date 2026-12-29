from types import SimpleNamespace
import pytest

from drawing_checker.history import (
    _dimension_patterns,
    compare_history,
)


def test_dimension_patterns_extracts_counts_and_values():
    dims = [
        SimpleNamespace(
            dtype="linear",
            measurement=25.0,
            has_tolerance=True,
            text_override=None,
        ),
        SimpleNamespace(
            dtype="linear",
            measurement=50.0,
            has_tolerance=False,
            text_override="50",
        ),
        SimpleNamespace(
            dtype="diameter",
            measurement=10.0,
            has_tolerance=True,
            text_override=None,
        ),
    ]

    data = SimpleNamespace(dims=dims)

    result = _dimension_patterns(data)

    assert result["dimension_count"] == 3
    assert result["dimension_types"] == {
        "diameter": 1,
        "linear": 2,
    }
    assert result["tolerance_count"] == 2
    assert result["override_count"] == 1
    assert len(result["dimension_values"]) == 3


def test_dimension_patterns_handles_empty_dimensions():
    data = SimpleNamespace(dims=[])

    result = _dimension_patterns(data)

    assert result["dimension_count"] == 0
    assert result["dimension_types"] == {}
    assert result["dimension_values"] == []
    assert result["tolerance_count"] == 0
    assert result["override_count"] == 0


def test_dimension_patterns_ignores_invalid_measurements():
    dims = [
        SimpleNamespace(
            dtype="linear",
            measurement=None,
            has_tolerance=False,
            text_override=None,
        ),
        SimpleNamespace(
            dtype="angular",
            measurement=float("nan"),
            has_tolerance=False,
            text_override=None,
        ),
    ]

    data = SimpleNamespace(dims=dims)

    result = _dimension_patterns(data)

    assert result["dimension_count"] == 2
    assert result["dimension_values"] == []

from drawing_checker.history import _features


def test_features_includes_dimension_patterns():
    dims = [
        SimpleNamespace(
            dtype="linear",
            measurement=25.0,
            has_tolerance=True,
            text_override=None,
            display_text=None,
        ),
        SimpleNamespace(
            dtype="diameter",
            measurement=12.0,
            has_tolerance=False,
            text_override=None,
            display_text=None,
        ),
    ]

    data = SimpleNamespace(
        dims=dims,
        circles=[],
        bbox=(0, 0, 100, 50),
        units="mm",
        material=None,
        texts=[],
        title_block={},
    )

    result = _features(data)

    assert "dimension_patterns" in result
    assert result["dimension_patterns"]["dimension_count"] == 2
    assert result["dimension_patterns"]["tolerance_count"] == 1

from drawing_checker.history import _dimension_similarity


def test_matching_dimension_patterns_have_zero_difference():
    patterns = {
        "dimension_count": 3,
        "dimension_types": {
            "linear": 2,
            "diameter": 1,
        },
        "tolerance_count": 1,
    }

    score = _dimension_similarity(patterns, patterns)

    assert score == 0.0


def test_different_dimension_types_have_higher_difference():
    current = {
        "dimension_count": 3,
        "dimension_types": {
            "linear": 3,
        },
        "tolerance_count": 0,
    }

    reference = {
        "dimension_count": 3,
        "dimension_types": {
            "linear": 1,
            "diameter": 2,
        },
        "tolerance_count": 0,
    }

    score = _dimension_similarity(current, reference)

    assert score > 0


def test_missing_legacy_dimension_patterns_are_neutral():
    current = {
        "dimension_count": 2,
        "dimension_types": {"linear": 2},
        "tolerance_count": 0,
    }

    assert _dimension_similarity(current, None) == 0.0
    assert _dimension_similarity(None, current) == 0.0

def test_similarity_ranks_matching_dimensions_first(tmp_path):
    from drawing_checker.history import HistoryDB
    import json

    db = HistoryDB(str(tmp_path / "similarity.db"))

    matching = {
        "w": 100,
        "h": 50,
        "units": "mm",
        "circle_layout": None,
        "dimension_patterns": {
            "dimension_count": 2,
            "dimension_types": {"linear": 2},
            "tolerance_count": 0,
        },
    }

    different = {
        "w": 100,
        "h": 50,
        "units": "mm",
        "circle_layout": None,
        "dimension_patterns": {
            "dimension_count": 2,
            "dimension_types": {"diameter": 2},
            "tolerance_count": 0,
        },
    }

    db.con.execute(
        "INSERT INTO drawings VALUES (?, ?, ?, ?)",
        ("different", "bracket", 1, json.dumps(different)),
    )

    db.con.execute(
        "INSERT INTO drawings VALUES (?, ?, ?, ?)",
        ("matching", "bracket", 1, json.dumps(matching)),
    )

    db.con.commit()

    current = dict(matching)

    results = db.similar("bracket", current, 0.25, 5)

    assert results[0][0] == "matching"

    db.con.close()

from drawing_checker.history import _unusual_dimensions


def test_h005_matching_dimensions_are_not_flagged():
    current = {
        "dimension_values": [{"type": "linear", "value": 50.0}]
    }
    refs = [
        ("A", {"dimension_patterns": {"dimension_values": [{"type": "linear", "value": 50.0}]}}),
        ("B", {"dimension_patterns": {"dimension_values": [{"type": "linear", "value": 50.005}]}}),
        ("C", {"dimension_patterns": {"dimension_values": [{"type": "linear", "value": 50.0}]}}),
    ]

    result = _unusual_dimensions(current, refs, 0.01, 0.8)

    assert result == []


def test_h005_unusual_dimension_is_reported():
    current = {
        "dimension_values": [{"type": "linear", "value": 60.0}]
    }
    refs = [
        ("A", {"dimension_patterns": {"dimension_values": [{"type": "linear", "value": 50.0}]}}),
        ("B", {"dimension_patterns": {"dimension_values": [{"type": "linear", "value": 50.0}]}}),
        ("C", {"dimension_patterns": {"dimension_values": [{"type": "linear", "value": 50.0}]}}),
    ]

    result = _unusual_dimensions(current, refs, 0.01, 0.8)

    assert len(result) == 1
    assert result[0]["value"] == 60.0


def test_h005_missing_reference_dimension_is_ignored():
    current = {
        "dimension_values": [{"type": "linear", "value": 60.0}]
    }
    refs = [
        ("A", {"dimension_patterns": {"dimension_values": [{"type": "linear", "value": 50.0}]}}),
        ("B", {"dimension_patterns": {"dimension_values": []}}),
        ("C", {"dimension_patterns": {"dimension_values": [{"type": "linear", "value": 50.0}]}}),
    ]

    result = _unusual_dimensions(current, refs, 0.01, 0.8)

    assert result == []


def test_h005_different_dimension_types_are_not_compared():
    current = {
        "dimension_values": [{"type": "radius", "value": 10.0}]
    }
    refs = [
        ("A", {"dimension_patterns": {"dimension_values": [{"type": "linear", "value": 10.0}]}}),
        ("B", {"dimension_patterns": {"dimension_values": [{"type": "linear", "value": 10.0}]}}),
        ("C", {"dimension_patterns": {"dimension_values": [{"type": "linear", "value": 10.0}]}}),
    ]

    result = _unusual_dimensions(current, refs, 0.01, 0.8)

    assert result == []


def test_h005_missing_dimension_history_is_ignored():
    current = {
        "dimension_values": [{"type": "linear", "value": 60.0}]
    }
    refs = [
        ("A", {}),
        ("B", {}),
        ("C", {}),
    ]

    result = _unusual_dimensions(current, refs, 0.01, 0.8)

    assert result == []

def test_compare_history_generates_h005():
    class FakeDB:
        def similar(self, category, features, size_tol, top_k):
            return [
                ("REF-A", {
                    "holes": [],
                    "dimension_patterns": {
                        "dimension_values": [
                            {"type": "linear", "value": 50.0}
                        ]
                    }
                }),
                ("REF-B", {
                    "holes": [],
                    "dimension_patterns": {
                        "dimension_values": [
                            {"type": "linear", "value": 50.0}
                        ]
                    }
                }),
                ("REF-C", {
                    "holes": [],
                    "dimension_patterns": {
                        "dimension_values": [
                            {"type": "linear", "value": 50.0}
                        ]
                    }
                }),
            ]

    dim = SimpleNamespace(
        dtype="linear",
        measurement=60.0,
        has_tolerance=False,
        text_override=None,
        display_text=None,
    )

    data = SimpleNamespace(
        dims=[dim],
        circles=[],
        bbox=(0, 0, 100, 50),
        units="mm",
        material=None,
        texts=[],
        title_block={},
    )

    cfg = {
        "history": {
            "top_k": 5,
            "min_refs": 3,
            "size_similarity": 0.25,
            "dimension_tolerance": 0.01,
            "dimension_agreement": 0.8,
        },
        "surface_finish_regex": r"Ra\s*[\d.]+",
        "heat_treatment_regex": r"HARDEN",
        "general_tolerance_regex": r"ISO\s*2768",
    }

    findings, ref_count = compare_history(
        data, cfg, "bracket", FakeDB()
    )

    h005 = [f for f in findings if f.code == "H005"]

    assert ref_count == 3
    assert len(h005) == 1
    assert "60" in h005[0].message
    assert "REF-A" in h005[0].message

def test_h005_multiple_dimensions_flags_only_unusual_value():
    current = {
        "dimension_values": [
            {"type": "linear", "value": 20.0},
            {"type": "linear", "value": 60.0},
        ]
    }

    refs = [
        ("A", {"dimension_patterns": {"dimension_values": [
            {"type": "linear", "value": 20.0},
            {"type": "linear", "value": 50.0},
        ]}}),
        ("B", {"dimension_patterns": {"dimension_values": [
            {"type": "linear", "value": 20.0},
            {"type": "linear", "value": 50.0},
        ]}}),
        ("C", {"dimension_patterns": {"dimension_values": [
            {"type": "linear", "value": 20.0},
            {"type": "linear", "value": 50.0},
        ]}}),
    ]

    result = _unusual_dimensions(current, refs, 0.01, 0.8)

    assert len(result) == 1
    assert result[0]["value"] == 60.0

def test_unusual_dimensions_one_to_one_matching():
    from drawing_checker.history import _unusual_dimensions

    current = {
        "dimension_values": [
            {"type": "linear", "value": 20},
            {"type": "linear", "value": 20},
            {"type": "linear", "value": 60},
        ]
    }

    references = [
        ("REF-001", {
            "dimension_patterns": {
                "dimension_values": [
                    {"type": "linear", "value": 20},
                    {"type": "linear", "value": 50},
                    {"type": "linear", "value": 50},
                ]
            }
        })
    ]

    result = _unusual_dimensions(
        current,
        references,
        tolerance=0.01,
        agreement=0.8,
    )

    assert len(result) == 2
    assert sorted(item["value"] for item in result) == [20, 60]

def test_unusual_dimensions_skips_missing_reference_type():
    from drawing_checker.history import _unusual_dimensions

    current = {
        "dimension_values": [
            {"type": "linear", "value": 60}
        ]
    }

    references = [
        ("REF-001", {
            "dimension_patterns": {
                "dimension_values": [
                    {"type": "linear", "value": 60}
                ]
            }
        }),
        ("REF-002", {
            "dimension_patterns": {
                "dimension_values": [
                    {"type": "diameter", "value": 20}
                ]
            }
        }),
    ]

    result = _unusual_dimensions(current, references, 0.01, 0.8)

    assert result == []


def test_unusual_dimensions_ignores_invalid_reference_values():
    from drawing_checker.history import _unusual_dimensions

    current = {
        "dimension_values": [
            {"type": "linear", "value": 60}
        ]
    }

    references = [
        ("REF-001", {
            "dimension_patterns": {
                "dimension_values": [
                    {"type": "linear", "value": None},
                    {"type": "linear", "value": float("nan")},
                    {"type": "linear", "value": 50},
                ]
            }
        })
    ]

    result = _unusual_dimensions(current, references, 0.01, 0.8)

    assert len(result) == 1
    assert result[0]["support"] == 0


def test_unusual_dimensions_uses_reference_agreement():
    from drawing_checker.history import _unusual_dimensions

    current = {
        "dimension_values": [
            {"type": "linear", "value": 60}
        ]
    }

    references = [
        (f"REF-{i}", {
            "dimension_patterns": {
                "dimension_values": [
                    {"type": "linear", "value": value}
                ]
            }
        })
        for i, value in enumerate([60, 60, 50, 50, 50])
    ]

    result = _unusual_dimensions(current, references, 0.01, 0.8)

    assert len(result) == 1
    assert result[0]["support"] == 2
    assert result[0]["reference_count"] == 5

def test_unusual_dimensions_handles_legacy_reference_records():
    from drawing_checker.history import _unusual_dimensions

    current = {
        "dimension_values": [
            {"type": "linear", "value": 60}
        ]
    }

    references = [
        ("OLD-001", {}),
        ("OLD-002", {"dimension_patterns": None}),
        ("OLD-003", {
            "dimension_patterns": {
                "dimension_values": None
            }
        }),
    ]

    result = _unusual_dimensions(
        current,
        references,
        tolerance=0.01,
        agreement=0.8,
    )

    assert result == []

def test_delete_drawing_also_deletes_revisions(tmp_path):
    from drawing_checker.history import HistoryDB

    db = HistoryDB(str(tmp_path / "history.db"))

    # Insert the parent drawing record.
    db.con.execute(
        "INSERT INTO drawings (id, category, approved, features) "
        "VALUES (?, ?, ?, ?)",
        ("PART-001", "bracket", 1, "{}"),
    )
    db.con.commit()

    db.save_revision(
        "PART-001",
        "A",
        {"w": 100, "h": 50},
    )

    db.save_revision(
        "PART-001",
        "B",
        {"w": 110, "h": 50},
    )

    assert db.list_revisions("PART-001") == ["A", "B"]

    assert db.delete("PART-001") is True
    assert db.list_revisions("PART-001") == []

    assert db.delete("PART-001") is False

    db.con.close()

def test_history_db_close(tmp_path):
    from drawing_checker.history import HistoryDB

    db = HistoryDB(str(tmp_path / "close_test.db"))

    db.close()

    import sqlite3
    with pytest.raises(sqlite3.ProgrammingError):
        db.list()

def test_similar_skips_corrupt_feature_records(tmp_path):
    from drawing_checker.history import HistoryDB

    db = HistoryDB(str(tmp_path / "corrupt_test.db"))

    db.con.execute(
        "INSERT INTO drawings VALUES (?, ?, ?, ?)",
        ("BAD-001", "BRACKET", 1, "{invalid json"),
    )

    db.con.execute(
        "INSERT INTO drawings VALUES (?, ?, ?, ?)",
        ("BAD-002", "BRACKET", 1, "[]"),
    )

    db.con.commit()

    result = db.similar(
        "BRACKET",
        {
            "w": 100,
            "h": 50,
            "units": "mm",
            "circle_layout": None,
            "dimension_patterns": None,
        },
        size_tol=0.25,
        k=5,
    )

    assert result == []

    db.close()