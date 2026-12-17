
from drawing_checker.models import DrawingData, ArcInfo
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


def get_g012(data):
    findings = run_geometry(data, CFG, "default")
    return [f for f in findings if f.code == "G012"]


def test_duplicate_arcs_same_angles():
    data = DrawingData(
        path="duplicate_arcs.dxf",
        arcs=[
            ArcInfo((0, 0), 10, 0, 90, "OUTLINE"),
            ArcInfo((0, 0), 10, 0, 90, "OUTLINE"),
        ],
    )

    assert len(get_g012(data)) == 1


def test_duplicate_arcs_angles_offset_by_360():
    data = DrawingData(
        path="angles_360.dxf",
        arcs=[
            ArcInfo((0, 0), 10, 0, 90, "OUTLINE"),
            ArcInfo((0, 0), 10, 360, 450, "OUTLINE"),
        ],
    )

    assert len(get_g012(data)) == 1


def test_duplicate_arcs_crossing_zero_degrees():
    data = DrawingData(
        path="cross_zero.dxf",
        arcs=[
            ArcInfo((0, 0), 10, 350, 20, "OUTLINE"),
            ArcInfo((0, 0), 10, 350, 20, "OUTLINE"),
        ],
    )

    assert len(get_g012(data)) == 1


def test_different_layers_are_not_duplicates():
    data = DrawingData(
        path="different_layers.dxf",
        arcs=[
            ArcInfo((0, 0), 10, 0, 90, "OUTLINE"),
            ArcInfo((0, 0), 10, 0, 90, "DETAIL"),
        ],
    )

    assert not get_g012(data)


def test_different_centers_are_not_duplicates():
    data = DrawingData(
        path="different_centers.dxf",
        arcs=[
            ArcInfo((0, 0), 10, 0, 90, "OUTLINE"),
            ArcInfo((1, 0), 10, 0, 90, "OUTLINE"),
        ],
    )

    assert not get_g012(data)


def test_different_radii_are_not_duplicates():
    data = DrawingData(
        path="different_radii.dxf",
        arcs=[
            ArcInfo((0, 0), 10, 0, 90, "OUTLINE"),
            ArcInfo((0, 0), 12, 0, 90, "OUTLINE"),
        ],
    )

    assert not get_g012(data)


def test_different_angular_spans_are_not_duplicates():
    data = DrawingData(
        path="different_angles.dxf",
        arcs=[
            ArcInfo((0, 0), 10, 0, 90, "OUTLINE"),
            ArcInfo((0, 0), 10, 0, 180, "OUTLINE"),
        ],
    )

    assert not get_g012(data)


def test_reversed_arc_direction_is_not_duplicate():
    data = DrawingData(
        path="reversed_arc.dxf",
        arcs=[
            ArcInfo((0, 0), 10, 0, 90, "OUTLINE"),
            ArcInfo((0, 0), 10, 90, 0, "OUTLINE"),
        ],
    )

    assert not get_g012(data)


def test_arcs_outside_tolerance_are_not_duplicates():
    data = DrawingData(
        path="outside_tolerance.dxf",
        arcs=[
            ArcInfo((0, 0), 10, 0, 90, "OUTLINE"),
            ArcInfo((0.02, 0), 10, 0, 90, "OUTLINE"),
        ],
    )

    assert not get_g012(data)
