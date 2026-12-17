from drawing_checker.models import DrawingData, TextInfo
from drawing_checker.geometry import run_geometry

CFG = {
    "match_tolerance": 0.01,
    "outline_layers": ["OUTLINE", "0", "VISIBLE"],
    "categories": {
        "default": {
            "min_edge_distance_factor": 0,
        }
    },
}


def get_g016(data):
    findings = run_geometry(data, CFG, "default")
    return [f for f in findings if f.code == "G016"]


def test_duplicate_text_same_location():
    data = DrawingData(
        path="duplicate_text.dxf",
        texts=[
            TextInfo("PART NO 123", (10, 20), layer="NOTES"),
            TextInfo("PART NO 123", (10, 20), layer="NOTES"),
        ],
    )
    assert len(get_g016(data)) == 1


def test_text_on_different_layers_is_not_duplicate():
    data = DrawingData(
        path="different_layers.dxf",
        texts=[
            TextInfo("PART NO 123", (10, 20), layer="NOTES"),
            TextInfo("PART NO 123", (10, 20), layer="DETAIL"),
        ],
    )
    assert not get_g016(data)


def test_text_within_tolerance_is_duplicate():
    data = DrawingData(
        path="within_tolerance.dxf",
        texts=[
            TextInfo("PART NO 123", (10, 20), layer="NOTES"),
            TextInfo("PART NO 123", (10.005, 20), layer="NOTES"),
        ],
    )
    assert len(get_g016(data)) == 1


def test_text_outside_tolerance_is_not_duplicate():
    data = DrawingData(
        path="outside_tolerance.dxf",
        texts=[
            TextInfo("PART NO 123", (10, 20), layer="NOTES"),
            TextInfo("PART NO 123", (10.02, 20), layer="NOTES"),
        ],
    )
    assert not get_g016(data)


def test_different_text_content_is_not_duplicate():
    data = DrawingData(
        path="different_text.dxf",
        texts=[
            TextInfo("PART NO 123", (10, 20), layer="NOTES"),
            TextInfo("PART NO 456", (10, 20), layer="NOTES"),
        ],
    )
    assert not get_g016(data)


def test_text_comparison_ignores_case_and_outer_spaces():
    data = DrawingData(
        path="normalized_text.dxf",
        texts=[
            TextInfo("  PART NO 123 ", (10, 20), layer="NOTES"),
            TextInfo("part no 123", (10, 20), layer="NOTES"),
        ],
    )
    assert len(get_g016(data)) == 1


def test_empty_text_is_ignored():
    data = DrawingData(
        path="empty_text.dxf",
        texts=[
            TextInfo("", (10, 20), layer="NOTES"),
            TextInfo("   ", (10, 20), layer="NOTES"),
        ],
    )
    assert not get_g016(data)


def test_duplicate_text_is_warning():
    data = DrawingData(
        path="warning.dxf",
        texts=[
            TextInfo("PART NO 123", (10, 20), layer="NOTES"),
            TextInfo("PART NO 123", (10, 20), layer="NOTES"),
        ],
    )
    findings = get_g016(data)
    assert findings[0].severity == "WARNING"