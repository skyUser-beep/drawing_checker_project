
from drawing_checker.models import DrawingData, PointInfo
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


def get_g015(data):
    findings = run_geometry(data, CFG, "default")
    return [f for f in findings if f.code == "G015"]


def test_duplicate_points_same_location():
    data = DrawingData(
        path="duplicate_points.dxf",
        points=[
            PointInfo((10, 20), "REFERENCE"),
            PointInfo((10, 20), "REFERENCE"),
        ],
    )

    assert len(get_g015(data)) == 1


def test_points_on_different_layers_are_not_duplicates():
    data = DrawingData(
        path="different_layers.dxf",
        points=[
            PointInfo((10, 20), "REFERENCE"),
            PointInfo((10, 20), "DETAIL"),
        ],
    )

    assert not get_g015(data)


def test_points_within_tolerance_are_duplicates():
    data = DrawingData(
        path="within_tolerance.dxf",
        points=[
            PointInfo((10, 20), "REFERENCE"),
            PointInfo((10.005, 20), "REFERENCE"),
        ],
    )

    assert len(get_g015(data)) == 1


def test_points_outside_tolerance_are_not_duplicates():
    data = DrawingData(
        path="outside_tolerance.dxf",
        points=[
            PointInfo((10, 20), "REFERENCE"),
            PointInfo((10.02, 20), "REFERENCE"),
        ],
    )

    assert not get_g015(data)


def test_empty_points_produce_no_findings():
    data = DrawingData(path="empty.dxf")

    assert not get_g015(data)


def test_duplicate_points_are_warning():
    data = DrawingData(
        path="warning.dxf",
        points=[
            PointInfo((10, 20), "REFERENCE"),
            PointInfo((10, 20), "REFERENCE"),
        ],
    )

    findings = get_g015(data)

    assert findings[0].severity == "WARNING"
