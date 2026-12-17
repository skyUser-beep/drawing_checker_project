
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


def get_g013(data):
    findings = run_geometry(data, CFG, "default")
    return [f for f in findings if f.code == "G013"]


def test_duplicate_circles_same_geometry():
    data = DrawingData(
        path="duplicate_circles.dxf",
        circles=[
            CircleInfo((0, 0), 10, "OUTLINE"),
            CircleInfo((0, 0), 10, "OUTLINE"),
        ],
    )

    assert len(get_g013(data)) == 1


def test_different_layers_are_not_duplicates():
    data = DrawingData(
        path="different_layers.dxf",
        circles=[
            CircleInfo((0, 0), 10, "OUTLINE"),
            CircleInfo((0, 0), 10, "DETAIL"),
        ],
    )

    assert not get_g013(data)


def test_different_centers_are_not_duplicates():
    data = DrawingData(
        path="different_centers.dxf",
        circles=[
            CircleInfo((0, 0), 10, "OUTLINE"),
            CircleInfo((1, 0), 10, "OUTLINE"),
        ],
    )

    assert not get_g013(data)


def test_different_radii_are_not_duplicates():
    data = DrawingData(
        path="different_radii.dxf",
        circles=[
            CircleInfo((0, 0), 10, "OUTLINE"),
            CircleInfo((0, 0), 12, "OUTLINE"),
        ],
    )

    assert not get_g013(data)


def test_circles_within_tolerance_are_duplicates():
    data = DrawingData(
        path="within_tolerance.dxf",
        circles=[
            CircleInfo((0, 0), 10, "OUTLINE"),
            CircleInfo((0.005, 0), 10.005, "OUTLINE"),
        ],
    )

    assert len(get_g013(data)) == 1


def test_circles_outside_tolerance_are_not_duplicates():
    data = DrawingData(
        path="outside_tolerance.dxf",
        circles=[
            CircleInfo((0, 0), 10, "OUTLINE"),
            CircleInfo((0.02, 0), 10, "OUTLINE"),
        ],
    )

    assert not get_g013(data)


def test_old_circle_constructor_still_works():
    circle = CircleInfo((0, 0), 10)

    assert circle.layer == ""
    assert circle.diameter == 20
