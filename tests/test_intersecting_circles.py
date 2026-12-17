
from drawing_checker.models import DrawingData, CircleInfo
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


def get_g014(data):
    findings = run_geometry(data, CFG, "default")
    return [f for f in findings if f.code == "G014"]


def test_intersecting_circles_are_detected():
    data = DrawingData(
        path="intersecting.dxf",
        circles=[
            CircleInfo((0, 0), 10, "OUTLINE"),
            CircleInfo((10, 0), 10, "OUTLINE"),
        ],
    )

    assert len(get_g014(data)) == 1


def test_different_layers_are_ignored():
    data = DrawingData(
        path="different_layers.dxf",
        circles=[
            CircleInfo((0, 0), 10, "OUTLINE"),
            CircleInfo((10, 0), 10, "DETAIL"),
        ],
    )

    assert not get_g014(data)


def test_duplicate_circles_are_not_intersections():
    data = DrawingData(
        path="duplicates.dxf",
        circles=[
            CircleInfo((0, 0), 10, "OUTLINE"),
            CircleInfo((0, 0), 10, "OUTLINE"),
        ],
    )

    assert not get_g014(data)


def test_concentric_circles_are_ignored():
    data = DrawingData(
        path="concentric.dxf",
        circles=[
            CircleInfo((0, 0), 10, "OUTLINE"),
            CircleInfo((0, 0), 5, "OUTLINE"),
        ],
    )

    assert not get_g014(data)


def test_contained_circles_are_ignored():
    data = DrawingData(
        path="contained.dxf",
        circles=[
            CircleInfo((0, 0), 10, "OUTLINE"),
            CircleInfo((2, 0), 2, "OUTLINE"),
        ],
    )

    assert not get_g014(data)


def test_external_tangent_circles_are_ignored():
    data = DrawingData(
        path="external_tangent.dxf",
        circles=[
            CircleInfo((0, 0), 5, "OUTLINE"),
            CircleInfo((10, 0), 5, "OUTLINE"),
        ],
    )

    assert not get_g014(data)


def test_internal_tangent_circles_are_ignored():
    data = DrawingData(
        path="internal_tangent.dxf",
        circles=[
            CircleInfo((0, 0), 10, "OUTLINE"),
            CircleInfo((5, 0), 5, "OUTLINE"),
        ],
    )

    assert not get_g014(data)


def test_separate_circles_are_ignored():
    data = DrawingData(
        path="separate.dxf",
        circles=[
            CircleInfo((0, 0), 5, "OUTLINE"),
            CircleInfo((20, 0), 5, "OUTLINE"),
        ],
    )

    assert not get_g014(data)
