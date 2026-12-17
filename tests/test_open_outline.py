from drawing_checker.models import DrawingData, LineInfo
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


def test_open_outline_is_detected():
    data = DrawingData(
        path="open.dxf",
        lines=[
            LineInfo((0, 0), (100, 0), "OUTLINE"),
            LineInfo((100, 0), (100, 50), "OUTLINE"),
            LineInfo((100, 50), (0, 50), "OUTLINE"),
        ],
    )

    findings = run_geometry(data, CFG, "default")

    g006 = [f for f in findings if f.code == "G006"]

    assert len(g006) == 1
    assert g006[0].severity == "WARNING"


def test_closed_outline_is_not_flagged():
    data = DrawingData(
        path="closed.dxf",
        lines=[
            LineInfo((0, 0), (100, 0), "OUTLINE"),
            LineInfo((100, 0), (100, 50), "OUTLINE"),
            LineInfo((100, 50), (0, 50), "OUTLINE"),
            LineInfo((0, 50), (0, 0), "OUTLINE"),
        ],
    )

    findings = run_geometry(data, CFG, "default")

    assert not any(f.code == "G006" for f in findings)


def test_non_outline_layer_is_ignored():
    data = DrawingData(
        path="detail.dxf",
        lines=[
            LineInfo((0, 0), (100, 0), "DETAIL"),
        ],
    )

    findings = run_geometry(data, CFG, "default")

    assert not any(f.code == "G006" for f in findings)