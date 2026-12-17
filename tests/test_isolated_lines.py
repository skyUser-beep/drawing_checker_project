
from drawing_checker.models import (
    DrawingData,
    LineInfo,
    PolylineInfo,
    ArcInfo,
)
from drawing_checker.geometry import run_geometry
from drawing_checker.geometry import _point_to_segment_distance


CFG = {
    "match_tolerance": 0.01,
    "outline_layers": ["OUTLINE", "0", "VISIBLE"],
    "categories": {
        "default": {
            "min_edge_distance_factor": 0,
        }
    },
}


def get_g010(data):
    findings = run_geometry(data, CFG, "default")
    return [f for f in findings if f.code == "G010"]


def test_isolated_outline_line_is_detected():
    data = DrawingData(
        path="isolated.dxf",
        lines=[LineInfo((0, 0), (10, 0), "OUTLINE")],
    )

    findings = get_g010(data)

    assert len(findings) == 1
    assert findings[0].severity == "SUGGESTION"


def test_line_connected_at_one_endpoint_is_not_isolated():
    data = DrawingData(
        path="connected.dxf",
        lines=[
            LineInfo((0, 0), (10, 0), "OUTLINE"),
            LineInfo((10, 0), (10, 10), "OUTLINE"),
        ],
    )

    assert not get_g010(data)


def test_closed_rectangle_has_no_isolated_lines():
    data = DrawingData(
        path="rectangle.dxf",
        lines=[
            LineInfo((0, 0), (100, 0), "OUTLINE"),
            LineInfo((100, 0), (100, 50), "OUTLINE"),
            LineInfo((100, 50), (0, 50), "OUTLINE"),
            LineInfo((0, 50), (0, 0), "OUTLINE"),
        ],
    )

    assert not get_g010(data)


def test_detail_layer_is_ignored():
    data = DrawingData(
        path="detail.dxf",
        lines=[LineInfo((0, 0), (10, 0), "DETAIL")],
    )

    assert not get_g010(data)


def test_two_separate_outline_lines_are_detected():
    data = DrawingData(
        path="separate.dxf",
        lines=[
            LineInfo((0, 0), (10, 0), "OUTLINE"),
            LineInfo((20, 0), (30, 0), "OUTLINE"),
        ],
    )

    assert len(get_g010(data)) == 2


def test_line_connected_to_polyline_vertex_is_not_isolated():
    data = DrawingData(
        path="polyline_connection.dxf",
        lines=[
            LineInfo((0, 0), (10, 0), "OUTLINE"),
        ],
        polylines=[
            PolylineInfo(
                vertices=[(10, 0), (10, 10), (20, 10)],
                closed=False,
                layer="OUTLINE",
            ),
        ],
    )

    assert not get_g010(data)


def test_line_connected_to_arc_endpoint_is_not_isolated():
    data = DrawingData(
        path="arc_connection.dxf",
        lines=[
            LineInfo((0, 0), (10, 0), "OUTLINE"),
        ],
        arcs=[
            ArcInfo(
                center=(10, 5),
                radius=5,
                start_angle=270,
                end_angle=180,
                layer="OUTLINE",
            ),
        ],
    )

    assert not get_g010(data)


def test_detail_polyline_does_not_connect_outline_line():
    data = DrawingData(
        path="detail_polyline.dxf",
        lines=[
            LineInfo((0, 0), (10, 0), "OUTLINE"),
        ],
        polylines=[
            PolylineInfo(
                vertices=[(10, 0), (10, 10)],
                closed=False,
                layer="DETAIL",
            ),
        ],
    )

    assert len(get_g010(data)) == 1


def test_point_to_segment_distance_on_segment():
    assert _point_to_segment_distance(
        (5, 0), (0, 0), (10, 0)
    ) == 0


def test_point_to_segment_distance_above_segment():
    assert _point_to_segment_distance(
        (5, 3), (0, 0), (10, 0)
    ) == 3


def test_point_to_segment_distance_beyond_endpoint():
    assert _point_to_segment_distance(
        (13, 0), (0, 0), (10, 0)
    ) == 3


def test_point_to_zero_length_segment():
    assert _point_to_segment_distance(
        (3, 4), (0, 0), (0, 0)
    ) == 5


def test_line_connected_to_middle_of_another_line():
    data = DrawingData(
        path="line_segment_connection.dxf",
        lines=[
            LineInfo((5, 0), (5, 10), "OUTLINE"),
            LineInfo((0, 0), (10, 0), "OUTLINE"),
        ],
    )

    assert not get_g010(data)


def test_line_connected_to_middle_of_polyline_segment():
    data = DrawingData(
        path="polyline_segment_connection.dxf",
        lines=[
            LineInfo((5, 0), (5, 10), "OUTLINE"),
        ],
        polylines=[
            PolylineInfo(
                vertices=[(0, 0), (10, 0)],
                closed=False,
                layer="OUTLINE",
            ),
        ],
    )

    assert not get_g010(data)


def test_curved_polyline_segment_is_not_treated_as_straight():
    data = DrawingData(
        path="curved_polyline.dxf",
        lines=[
            LineInfo((5, 0), (5, 10), "OUTLINE"),
        ],
        polylines=[
            PolylineInfo(
                vertices=[(0, 0), (10, 0)],
                closed=False,
                bulges=[1.0, 0.0],
                layer="OUTLINE",
            ),
        ],
    )

    assert len(get_g010(data)) == 1
