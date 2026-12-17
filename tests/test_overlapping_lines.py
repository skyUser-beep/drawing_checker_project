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


def test_partial_overlap_is_detected():
    data = DrawingData(
        path="overlap.dxf",
        lines=[
            LineInfo((0, 0), (100, 0), "OUTLINE"),
            LineInfo((50, 0), (150, 0), "OUTLINE"),
        ],
    )

    findings = run_geometry(data, CFG, "default")

    assert len([f for f in findings if f.code == "G008"]) == 1


def test_different_layers_are_ignored():
    data = DrawingData(
        path="layers.dxf",
        lines=[
            LineInfo((0, 0), (100, 0), "OUTLINE"),
            LineInfo((50, 0), (150, 0), "DETAIL"),
        ],
    )

    findings = run_geometry(data, CFG, "default")

    assert not any(f.code == "G008" for f in findings)


def test_parallel_lines_without_overlap_are_ignored():
    data = DrawingData(
        path="parallel.dxf",
        lines=[
            LineInfo((0, 0), (100, 0), "OUTLINE"),
            LineInfo((0, 5), (100, 5), "OUTLINE"),
        ],
    )

    findings = run_geometry(data, CFG, "default")

    assert not any(f.code == "G008" for f in findings)


def test_endpoint_touch_is_not_overlap():
    data = DrawingData(
        path="touch.dxf",
        lines=[
            LineInfo((0, 0), (50, 0), "OUTLINE"),
            LineInfo((50, 0), (100, 0), "OUTLINE"),
        ],
    )

    findings = run_geometry(data, CFG, "default")

    assert not any(f.code == "G008" for f in findings)


def test_identical_lines_are_handled_by_g007_only():
    data = DrawingData(
        path="identical.dxf",
        lines=[
            LineInfo((0, 0), (100, 0), "OUTLINE"),
            LineInfo((0, 0), (100, 0), "OUTLINE"),
        ],
    )

    findings = run_geometry(data, CFG, "default")

    assert any(f.code == "G007" for f in findings)
    assert not any(f.code == "G008" for f in findings)


def test_overlap_smaller_than_tolerance_is_ignored():
    data = DrawingData(
        path="tiny-overlap.dxf",
        lines=[
            LineInfo((0, 0), (50, 0), "OUTLINE"),
            LineInfo((49.995, 0), (100, 0), "OUTLINE"),
        ],
    )

    findings = run_geometry(data, CFG, "default")

    assert not any(f.code == "G008" for f in findings)