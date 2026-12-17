
from drawing_checker.models import DrawingData, PolylineInfo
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


def get_g011(data):
    findings = run_geometry(data, CFG, "default")
    return [f for f in findings if f.code == "G011"]


def test_duplicate_open_polylines_same_direction():
    data = DrawingData(
        path="duplicate_polyline.dxf",
        polylines=[
            PolylineInfo(
                [(0, 0), (10, 0), (10, 10)],
                False,
                layer="OUTLINE",
            ),
            PolylineInfo(
                [(0, 0), (10, 0), (10, 10)],
                False,
                layer="OUTLINE",
            ),
        ],
    )

    assert len(get_g011(data)) == 1


def test_duplicate_open_polylines_reverse_direction():
    data = DrawingData(
        path="reverse_polyline.dxf",
        polylines=[
            PolylineInfo(
                [(0, 0), (10, 0), (10, 10)],
                False,
                layer="OUTLINE",
            ),
            PolylineInfo(
                [(10, 10), (10, 0), (0, 0)],
                False,
                layer="OUTLINE",
            ),
        ],
    )

    assert len(get_g011(data)) == 1


def test_duplicate_closed_polylines_different_start_vertex():
    data = DrawingData(
        path="rotated_start.dxf",
        polylines=[
            PolylineInfo(
                [(0, 0), (10, 0), (10, 10), (0, 10)],
                True,
                layer="OUTLINE",
            ),
            PolylineInfo(
                [(10, 10), (0, 10), (0, 0), (10, 0)],
                True,
                layer="OUTLINE",
            ),
        ],
    )

    assert len(get_g011(data)) == 1


def test_duplicate_closed_polylines_reverse_direction():
    data = DrawingData(
        path="reverse_closed.dxf",
        polylines=[
            PolylineInfo(
                [(0, 0), (10, 0), (10, 10), (0, 10)],
                True,
                layer="OUTLINE",
            ),
            PolylineInfo(
                [(0, 10), (10, 10), (10, 0), (0, 0)],
                True,
                layer="OUTLINE",
            ),
        ],
    )

    assert len(get_g011(data)) == 1


def test_different_layers_are_not_duplicates():
    data = DrawingData(
        path="different_layers.dxf",
        polylines=[
            PolylineInfo(
                [(0, 0), (10, 0)],
                False,
                layer="OUTLINE",
            ),
            PolylineInfo(
                [(0, 0), (10, 0)],
                False,
                layer="DETAIL",
            ),
        ],
    )

    assert not get_g011(data)


def test_different_vertices_are_not_duplicates():
    data = DrawingData(
        path="different_vertices.dxf",
        polylines=[
            PolylineInfo(
                [(0, 0), (10, 0), (10, 10)],
                False,
                layer="OUTLINE",
            ),
            PolylineInfo(
                [(0, 0), (10, 0), (20, 10)],
                False,
                layer="OUTLINE",
            ),
        ],
    )

    assert not get_g011(data)


def test_open_and_closed_polylines_are_not_duplicates():
    data = DrawingData(
        path="open_closed.dxf",
        polylines=[
            PolylineInfo(
                [(0, 0), (10, 0), (10, 10)],
                False,
                layer="OUTLINE",
            ),
            PolylineInfo(
                [(0, 0), (10, 0), (10, 10)],
                True,
                layer="OUTLINE",
            ),
        ],
    )

    assert not get_g011(data)


def test_polylines_outside_tolerance_are_not_duplicates():
    data = DrawingData(
        path="outside_tolerance.dxf",
        polylines=[
            PolylineInfo(
                [(0, 0), (10, 0)],
                False,
                layer="OUTLINE",
            ),
            PolylineInfo(
                [(0.02, 0), (10.02, 0)],
                False,
                layer="OUTLINE",
            ),
        ],
    )

    assert not get_g011(data)


def test_curved_polylines_are_skipped():
    data = DrawingData(
        path="curved.dxf",
        polylines=[
            PolylineInfo(
                [(0, 0), (10, 0)],
                False,
                bulges=[1.0, 0.0],
                layer="OUTLINE",
            ),
            PolylineInfo(
                [(0, 0), (10, 0)],
                False,
                bulges=[1.0, 0.0],
                layer="OUTLINE",
            ),
        ],
    )

    assert not get_g011(data)
