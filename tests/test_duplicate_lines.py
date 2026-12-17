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


def test_duplicate_lines_same_direction():
    data = DrawingData(
        path="duplicate.dxf",
        lines=[
            LineInfo((0, 0), (100, 0), "OUTLINE"),
            LineInfo((0, 0), (100, 0), "OUTLINE"),
        ],
    )

    findings = run_geometry(data, CFG, "default")

    assert len([f for f in findings if f.code == "G007"]) == 1


def test_duplicate_lines_reverse_direction():
    data = DrawingData(
        path="reverse.dxf",
        lines=[
            LineInfo((0, 0), (100, 0), "OUTLINE"),
            LineInfo((100, 0), (0, 0), "OUTLINE"),
        ],
    )

    findings = run_geometry(data, CFG, "default")

    assert len([f for f in findings if f.code == "G007"]) == 1


def test_different_layers_are_not_duplicates():
    data = DrawingData(
        path="layers.dxf",
        lines=[
            LineInfo((0, 0), (100, 0), "OUTLINE"),
            LineInfo((0, 0), (100, 0), "DETAIL"),
        ],
    )

    findings = run_geometry(data, CFG, "default")

    assert not any(f.code == "G007" for f in findings)


def test_different_lengths_are_not_duplicates():
    data = DrawingData(
        path="different.dxf",
        lines=[
            LineInfo((0, 0), (100, 0), "OUTLINE"),
            LineInfo((0, 0), (90, 0), "OUTLINE"),
        ],
    )

    findings = run_geometry(data, CFG, "default")

    assert not any(f.code == "G007" for f in findings)

def test_nearly_identical_lines_across_rounding_boundary():
    data = DrawingData(
        path="boundary.dxf",
        lines=[
            LineInfo((0.0049, 0), (100.0049, 0), "OUTLINE"),
            LineInfo((0.0051, 0), (100.0051, 0), "OUTLINE"),
        ],
    )

    findings = run_geometry(data, CFG, "default")

    assert len([f for f in findings if f.code == "G007"]) == 1


def test_lines_outside_tolerance_are_not_duplicates():
    data = DrawingData(
        path="outside.dxf",
        lines=[
            LineInfo((0, 0), (100, 0), "OUTLINE"),
            LineInfo((0.02, 0), (100.02, 0), "OUTLINE"),
        ],
    )

    findings = run_geometry(data, CFG, "default")

    assert not any(f.code == "G007" for f in findings)