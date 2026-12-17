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


def get_g018(data):
    findings = run_geometry(data, CFG, "default")
    return [f for f in findings if f.code == "G018"]


def make_data(texts, bbox=(0, 0, 100, 100), source="dxf"):
    return DrawingData(
        path="boundary_test.dxf",
        source=source,
        texts=texts,
        bbox=bbox,
    )


def test_text_inside_boundary_is_ignored():
    data = make_data([
        TextInfo("PART NO 123", (50, 50)),
    ])

    assert not get_g018(data)


def test_text_outside_boundary_is_suggestion():
    data = make_data([
        TextInfo("OUTSIDE NOTE", (120, 50), layer="NOTES"),
    ])

    findings = get_g018(data)

    assert len(findings) == 1
    assert findings[0].severity == "SUGGESTION"


def test_paper_space_text_is_ignored():
    data = make_data([
        TextInfo(
            "TITLE BLOCK",
            (120, 50),
            layer="TITLE",
            space="paper",
        ),
    ])

    assert not get_g018(data)


def test_empty_text_is_ignored():
    data = make_data([
        TextInfo("", (120, 50)),
        TextInfo("   ", (120, 60)),
    ])

    assert not get_g018(data)


def test_missing_boundary_is_ignored():
    data = make_data(
        [TextInfo("OUTSIDE NOTE", (120, 50))],
        bbox=None,
    )

    assert not get_g018(data)


def test_text_within_tolerance_is_ignored():
    data = make_data([
        TextInfo("EDGE NOTE", (-0.005, 50)),
    ])

    assert not get_g018(data)


def test_text_beyond_tolerance_is_flagged():
    data = make_data([
        TextInfo("OUTSIDE NOTE", (-0.02, 50)),
    ])

    assert len(get_g018(data)) == 1


def test_image_source_is_ignored():
    data = make_data(
        [TextInfo("OCR TEXT", (120, 50))],
        source="image",
    )

    assert not get_g018(data)