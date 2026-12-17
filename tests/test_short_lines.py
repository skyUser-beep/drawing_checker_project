from drawing_checker.models import DrawingData, LineInfo
from drawing_checker.geometry import run_geometry


CFG = {
    "match_tolerance": 0.01,
    "short_line_threshold": 0.01,
    "outline_layers": ["OUTLINE", "0", "VISIBLE"],
    "categories": {
        "default": {
            "min_edge_distance_factor": 0,
        }
    },
}


def get_g009(data):
    findings = run_geometry(data, CFG, "default")
    return [f for f in findings if f.code == "G009"]


def test_zero_length_line_is_detected():
    data = DrawingData(
        path="zero.dxf",
        lines=[LineInfo((10, 10), (10, 10), "OUTLINE")],
    )

    findings = get_g009(data)

    assert len(findings) == 1
    assert findings[0].title == "Zero-length line"


def test_short_line_is_detected():
    data = DrawingData(
        path="short.dxf",
        lines=[LineInfo((0, 0), (0.005, 0), "OUTLINE")],
    )

    assert len(get_g009(data)) == 1


def test_line_above_threshold_is_ignored():
    data = DrawingData(
        path="normal.dxf",
        lines=[LineInfo((0, 0), (10, 0), "OUTLINE")],
    )

    assert not get_g009(data)


def test_line_exactly_at_threshold_is_detected():
    data = DrawingData(
        path="boundary.dxf",
        lines=[LineInfo((0, 0), (0.01, 0), "OUTLINE")],
    )

    assert len(get_g009(data)) == 1


def test_short_line_on_different_layer_is_detected():
    data = DrawingData(
        path="detail.dxf",
        lines=[LineInfo((0, 0), (0.005, 0), "DETAIL")],
    )

    assert len(get_g009(data)) == 1