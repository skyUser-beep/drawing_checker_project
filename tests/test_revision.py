
from drawing_checker.revision import revision_features, compare_revisions
from drawing_checker.models import (
    DrawingData,
    CircleInfo,
    LineInfo,
    ArcInfo,
    SplineInfo,
    PolylineInfo,
)
import ezdxf
from drawing_checker.extractor import extract


def make_drawing(
    material="Steel",
    drawing_no="DWG-001",
    revision="A",
    size=(100, 50),
    holes=None,
    lines=None,
    polylines=None,
    arcs=None,
    splines=None,
):
    return DrawingData(
        path="test.dxf",
        title_block={
            "material": material,
            "drawing_no": drawing_no,
            "revision": revision,
            "scale": "1:1",
            "units": "mm",
        },
        bbox=(0, 0, size[0], size[1]),
        circles=[
            CircleInfo(center=(x, y), radius=d / 2)
            for x, y, d in (holes or [])
        ],
        lines=[
            LineInfo(start=start, end=end, layer=layer)
            for start, end, layer in (lines or [])
        ],
        polylines=[
            PolylineInfo(
                vertices=vertices,
                closed=closed,
                bulges=bulges,
                layer=layer,
            )
            for vertices, closed, bulges, layer in (polylines or [])
        ],
        arcs=[
            ArcInfo(
                center=center,
                radius=radius,
                start_angle=start_angle,
                end_angle=end_angle,
                layer=layer,
            )
            for center, radius, start_angle, end_angle, layer in (arcs or [])
        ],
        splines=splines or [],
    )


def test_revision_features_extracts_title_block_and_size():
    data = make_drawing()

    features = revision_features(data)

    assert features["title_block"]["material"] == "Steel"
    assert features["title_block"]["drawing_no"] == "DWG-001"
    assert features["title_block"]["revision"] == "A"
    assert features["size"] == [100, 50]


def test_revision_features_extracts_holes():
    data = make_drawing(holes=[(10, 20, 8), (30, 40, 6)])

    features = revision_features(data)

    assert len(features["holes"]) == 2
    assert {"x": 10, "y": 20, "d": 8} in features["holes"]
    assert {"x": 30, "y": 40, "d": 6} in features["holes"]


def test_compare_revisions_detects_material_change():
    old = revision_features(make_drawing(material="Steel"))
    new = revision_features(make_drawing(material="Aluminium"))

    findings = compare_revisions(old, new)

    assert any(
        finding.code == "REV001"
        and "Material changed" in finding.title
        for finding in findings
    )


def test_compare_revisions_detects_size_change():
    old = revision_features(make_drawing(size=(100, 50)))
    new = revision_features(make_drawing(size=(120, 50)))

    findings = compare_revisions(old, new)

    assert any(finding.code == "REV005" for finding in findings)


def test_compare_revisions_detects_added_hole():
    old = revision_features(make_drawing())
    new = revision_features(
        make_drawing(holes=[(25, 25, 8)])
    )

    findings = compare_revisions(old, new)

    assert any(
        finding.code == "REV003"
        and finding.title == "Hole added"
        for finding in findings
    )


def test_identical_revisions_report_no_differences():
    old = revision_features(make_drawing())
    new = revision_features(make_drawing())

    findings = compare_revisions(old, new)

    assert len(findings) == 1
    assert findings[0].code == "REV006"

def test_revision_features_extracts_lines():
    data = make_drawing(
        lines=[((0, 0), (10, 0), "OUTLINE")]
    )

    features = revision_features(data)

    assert len(features["lines"]) == 1
    assert features["lines"][0]["start"] == [0, 0]
    assert features["lines"][0]["end"] == [10, 0]
    assert features["lines"][0]["layer"] == "OUTLINE"


def test_reversed_line_endpoints_are_unchanged():
    old = revision_features(make_drawing(
        lines=[((0, 0), (10, 0), "OUTLINE")]
    ))
    new = revision_features(make_drawing(
        lines=[((10, 0), (0, 0), "OUTLINE")]
    ))

    findings = compare_revisions(old, new)

    assert not any(f.code == "REV007" for f in findings)


def test_compare_revisions_detects_added_line():
    old = revision_features(make_drawing())
    new = revision_features(make_drawing(
        lines=[((0, 0), (10, 0), "OUTLINE")]
    ))

    findings = compare_revisions(old, new)

    assert any(
        f.code == "REV007" and "added" in f.title.lower()
        for f in findings
    )


def test_compare_revisions_detects_removed_line():
    old = revision_features(make_drawing(
        lines=[((0, 0), (10, 0), "OUTLINE")]
    ))
    new = revision_features(make_drawing())

    findings = compare_revisions(old, new)

    assert any(
        f.code == "REV007" and "removed" in f.title.lower()
        for f in findings
    )


def test_compare_revisions_detects_moved_line():
    old = revision_features(make_drawing(
        lines=[((0, 0), (10, 0), "OUTLINE")]
    ))
    new = revision_features(make_drawing(
        lines=[((0, 5), (10, 5), "OUTLINE")]
    ))

    findings = compare_revisions(old, new)

    assert any(
        f.code == "REV007" and "moved" in f.title.lower()
        for f in findings
    )


def test_compare_revisions_detects_changed_line_length():
    old = revision_features(make_drawing(
        lines=[((0, 0), (10, 0), "OUTLINE")]
    ))
    new = revision_features(make_drawing(
        lines=[((0, 0), (15, 0), "OUTLINE")]
    ))

    findings = compare_revisions(old, new)

    assert any(
        f.code == "REV007" and "length" in f.title.lower()
        for f in findings
    )

def test_revision_features_extracts_polylines():
    data = make_drawing(
        polylines=[
            (
                [(0, 0), (10, 0), (10, 10)],
                True,
                [0.0, 0.0, 0.0],
                "OUTLINE",
            )
        ]
    )

    features = revision_features(data)

    assert len(features["polylines"]) == 1
    assert features["polylines"][0]["closed"] is True
    assert features["polylines"][0]["layer"] == "OUTLINE"
    assert len(features["polylines"][0]["vertices"]) == 3


def test_compare_revisions_detects_added_polyline():
    old = revision_features(make_drawing())
    new = revision_features(make_drawing(
        polylines=[
            ([(0, 0), (10, 0)], False, [0, 0], "OUTLINE")
        ]
    ))

    findings = compare_revisions(old, new)

    assert any(
        f.code == "REV008" and "added" in f.title.lower()
        for f in findings
    )


def test_compare_revisions_detects_removed_polyline():
    old = revision_features(make_drawing(
        polylines=[
            ([(0, 0), (10, 0)], False, [0, 0], "OUTLINE")
        ]
    ))
    new = revision_features(make_drawing())

    findings = compare_revisions(old, new)

    assert any(
        f.code == "REV008" and "removed" in f.title.lower()
        for f in findings
    )


def test_compare_revisions_detects_vertex_change():
    old = revision_features(make_drawing(
        polylines=[
            ([(0, 0), (10, 0), (10, 10)], False, [0, 0, 0], "OUTLINE")
        ]
    ))
    new = revision_features(make_drawing(
        polylines=[
            ([(0, 0), (12, 0), (10, 10)], False, [0, 0, 0], "OUTLINE")
        ]
    ))

    findings = compare_revisions(old, new)

    assert any(
        f.code == "REV008" and "changed" in f.title.lower()
        for f in findings
    )


def test_compare_revisions_detects_closed_state_change():
    old = revision_features(make_drawing(
        polylines=[
            ([(0, 0), (10, 0), (10, 10)], False, [0, 0, 0], "OUTLINE")
        ]
    ))
    new = revision_features(make_drawing(
        polylines=[
            ([(0, 0), (10, 0), (10, 10)], True, [0, 0, 0], "OUTLINE")
        ]
    ))

    findings = compare_revisions(old, new)

    assert any(
        f.code == "REV008" and "closed" in f.title.lower()
        for f in findings
    )


def test_compare_revisions_detects_bulge_change():
    old = revision_features(make_drawing(
        polylines=[
            ([(0, 0), (10, 0)], False, [0, 0], "OUTLINE")
        ]
    ))
    new = revision_features(make_drawing(
        polylines=[
            ([(0, 0), (10, 0)], False, [0.5, 0], "OUTLINE")
        ]
    ))

    findings = compare_revisions(old, new)

    assert any(
        f.code == "REV008" and "curve" in f.title.lower()
        for f in findings
    )


def test_compare_revisions_detects_polyline_layer_change():
    old = revision_features(make_drawing(
        polylines=[
            ([(0, 0), (10, 0)], False, [0, 0], "OUTLINE")
        ]
    ))
    new = revision_features(make_drawing(
        polylines=[
            ([(0, 0), (10, 0)], False, [0, 0], "CENTER")
        ]
    ))

    findings = compare_revisions(old, new)

    assert any(f.code == "REV008" for f in findings)


def test_reversed_open_polyline_is_unchanged():
    old = revision_features(make_drawing(
        polylines=[
            ([(0, 0), (10, 0), (10, 10)], False, [0, 0, 0], "OUTLINE")
        ]
    ))
    new = revision_features(make_drawing(
        polylines=[
            ([(10, 10), (10, 0), (0, 0)], False, [0, 0, 0], "OUTLINE")
        ]
    ))

    findings = compare_revisions(old, new)

    assert not any(f.code == "REV008" for f in findings)


def test_rotated_closed_polyline_is_unchanged():
    old = revision_features(make_drawing(
        polylines=[
            ([(0, 0), (10, 0), (10, 10)], True, [0, 0, 0], "OUTLINE")
        ]
    ))
    new = revision_features(make_drawing(
        polylines=[
            ([(10, 0), (10, 10), (0, 0)], True, [0, 0, 0], "OUTLINE")
        ]
    ))

    findings = compare_revisions(old, new)

    assert not any(f.code == "REV008" for f in findings)

def test_revision_features_extracts_arcs():
    data = make_drawing(
        arcs=[
            ((10, 20), 5, 30, 120, "ARC_LAYER")
        ]
    )

    features = revision_features(data)

    assert len(features["arcs"]) == 1
    arc = features["arcs"][0]

    assert arc["center"] == [10, 20]
    assert arc["radius"] == 5
    assert arc["start_angle"] == 30
    assert arc["end_angle"] == 120
    assert arc["layer"] == "ARC_LAYER"

def test_compare_revisions_detects_added_arc():
    old = revision_features(make_drawing())
    new = revision_features(make_drawing(
        arcs=[((10, 20), 5, 30, 120, "ARC")]
    ))

    findings = compare_revisions(old, new)

    assert any(
        f.code == "REV009" and "added" in f.title.lower()
        for f in findings
    )


def test_compare_revisions_detects_removed_arc():
    old = revision_features(make_drawing(
        arcs=[((10, 20), 5, 30, 120, "ARC")]
    ))
    new = revision_features(make_drawing())

    findings = compare_revisions(old, new)

    assert any(
        f.code == "REV009" and "removed" in f.title.lower()
        for f in findings
    )


def test_compare_revisions_detects_arc_center_moved():
    old = revision_features(make_drawing(
        arcs=[((10, 20), 5, 30, 120, "ARC")]
    ))
    new = revision_features(make_drawing(
        arcs=[((12, 20), 5, 30, 120, "ARC")]
    ))

    findings = compare_revisions(old, new)

    assert any(
        f.code == "REV009" and "center moved" in f.title.lower()
        for f in findings
    )


def test_compare_revisions_detects_arc_radius_changed():
    old = revision_features(make_drawing(
        arcs=[((10, 20), 5, 30, 120, "ARC")]
    ))
    new = revision_features(make_drawing(
        arcs=[((10, 20), 7, 30, 120, "ARC")]
    ))

    findings = compare_revisions(old, new)

    assert any(
        f.code == "REV009" and "radius changed" in f.title.lower()
        for f in findings
    )


def test_compare_revisions_detects_arc_angle_changed():
    old = revision_features(make_drawing(
        arcs=[((10, 20), 5, 30, 120, "ARC")]
    ))
    new = revision_features(make_drawing(
        arcs=[((10, 20), 5, 45, 120, "ARC")]
    ))

    findings = compare_revisions(old, new)

    assert any(
        f.code == "REV009" and "angle changed" in f.title.lower()
        for f in findings
    )


def test_compare_revisions_detects_arc_layer_changed():
    old = revision_features(make_drawing(
        arcs=[((10, 20), 5, 30, 120, "OUTLINE")]
    ))
    new = revision_features(make_drawing(
        arcs=[((10, 20), 5, 30, 120, "CENTER")]
    ))

    findings = compare_revisions(old, new)

    assert any(
        f.code == "REV009" and "layer changed" in f.title.lower()
        for f in findings
    )


def test_angle_wraparound_0_and_360_are_equivalent():
    old = revision_features(make_drawing(
        arcs=[((10, 20), 5, 0, 90, "ARC")]
    ))
    new = revision_features(make_drawing(
        arcs=[((10, 20), 5, 360, 90, "ARC")]
    ))

    findings = compare_revisions(old, new)

    assert not any(f.code == "REV009" for f in findings)

def test_extract_reads_spline_from_dxf(tmp_path):
    dxf_path = tmp_path / "spline_test.dxf"

    doc = ezdxf.new()
    msp = doc.modelspace()

    # Fit-point based spline
    msp.add_spline(
        fit_points=[
            (0, 0),
            (5, 10),
            (10, 0),
        ],
        degree=2,
        dxfattribs={"layer": "FIT_SPLINE"},
    )

    # Control-point based spline
    msp.add_open_spline(
        control_points=[
            (20, 0),
            (25, 10),
            (30, 0),
        ],
        degree=2,
        dxfattribs={"layer": "CONTROL_SPLINE"},
    )
    doc.saveas(dxf_path)

    data = extract(str(dxf_path))

    assert len(data.splines) == 2

    fit_spline = next(
        s for s in data.splines if s.layer == "FIT_SPLINE"
    )
    control_spline = next(
        s for s in data.splines if s.layer == "CONTROL_SPLINE"
    )

    assert fit_spline.degree == 2
    assert len(fit_spline.fit_points) == 3

    assert control_spline.degree == 2
    assert len(control_spline.control_points) == 3
    assert len(control_spline.knots) > 0

def test_revision_features_extracts_splines():
    data = make_drawing(
        splines=[
            SplineInfo(
                control_points=[
                    (0, 0),
                    (5, 10),
                    (10, 0),
                ],
                degree=2,
                knots=[0, 0, 0, 1, 1, 1],
                layer="CURVE",
            )
        ]
    )

    features = revision_features(data)

    assert len(features["splines"]) == 1

    spline = features["splines"][0]

    assert spline["degree"] == 2
    assert spline["layer"] == "CURVE"
    assert len(spline["control_points"]) == 3
    assert len(spline["knots"]) == 6
    assert spline["fit_points"] == []

def spline_features(*splines):
    return revision_features(
        make_drawing(splines=list(splines))
    )

def test_revision_detects_spline_added():
    old = spline_features()
    new = spline_features(
        SplineInfo(
            control_points=[(0, 0), (5, 10), (10, 0)],
            degree=2,
            knots=[0, 0, 0, 1, 1, 1],
            layer="CURVE",
        )
    )

    findings = compare_revisions(old, new)

    assert any(
        f.code == "REV010" and f.title == "Spline added"
        for f in findings
    )


def test_revision_detects_spline_removed():
    old = spline_features(
        SplineInfo(
            control_points=[(0, 0), (5, 10), (10, 0)],
            degree=2,
            knots=[0, 0, 0, 1, 1, 1],
            layer="CURVE",
        )
    )
    new = spline_features()

    findings = compare_revisions(old, new)

    assert any(
        f.code == "REV010" and f.title == "Spline removed"
        for f in findings
    )


def test_revision_detects_spline_geometry_changed():
    old = spline_features(
        SplineInfo(
            control_points=[(0, 0), (5, 10), (10, 0)],
            degree=2,
            knots=[0, 0, 0, 1, 1, 1],
            layer="CURVE",
        )
    )
    new = spline_features(
        SplineInfo(
            control_points=[(0, 0), (5, 12), (10, 0)],
            degree=2,
            knots=[0, 0, 0, 1, 1, 1],
            layer="CURVE",
        )
    )

    findings = compare_revisions(old, new)

    assert any(
        f.code == "REV010"
        and f.title == "Spline geometry changed"
        for f in findings
    )


def test_revision_detects_spline_knots_changed():
    old = spline_features(
        SplineInfo(
            control_points=[(0, 0), (5, 10), (10, 0)],
            degree=2,
            knots=[0, 0, 0, 1, 1, 1],
            layer="CURVE",
        )
    )
    new = spline_features(
        SplineInfo(
            control_points=[(0, 0), (5, 10), (10, 0)],
            degree=2,
            knots=[0, 0, 0, 2, 2, 2],
            layer="CURVE",
        )
    )

    findings = compare_revisions(old, new)

    assert any(
        f.code == "REV010"
        and f.title == "Spline knot data changed"
        for f in findings
    )


def test_revision_detects_spline_weights_changed():
    old = spline_features(
        SplineInfo(
            control_points=[(0, 0), (5, 10), (10, 0)],
            degree=2,
            knots=[0, 0, 0, 1, 1, 1],
            weights=[1, 1, 1],
            layer="CURVE",
        )
    )
    new = spline_features(
        SplineInfo(
            control_points=[(0, 0), (5, 10), (10, 0)],
            degree=2,
            knots=[0, 0, 0, 1, 1, 1],
            weights=[1, 2, 1],
            layer="CURVE",
        )
    )

    findings = compare_revisions(old, new)

    assert any(
        f.code == "REV010"
        and f.title == "Spline weights changed"
        for f in findings
    )


def test_revision_detects_spline_layer_changed():
    old = spline_features(
        SplineInfo(
            control_points=[(0, 0), (5, 10), (10, 0)],
            degree=2,
            knots=[0, 0, 0, 1, 1, 1],
            layer="OLD_LAYER",
        )
    )
    new = spline_features(
        SplineInfo(
            control_points=[(0, 0), (5, 10), (10, 0)],
            degree=2,
            knots=[0, 0, 0, 1, 1, 1],
            layer="NEW_LAYER",
        )
    )

    findings = compare_revisions(old, new)

    assert any(
        f.code == "REV010"
        and f.title == "Spline layer changed"
        for f in findings
    )


def test_revision_reports_unchanged_spline():
    spline = SplineInfo(
        control_points=[(0, 0), (5, 10), (10, 0)],
        degree=2,
        knots=[0, 0, 0, 1, 1, 1],
        layer="CURVE",
    )

    old = spline_features(spline)
    new = spline_features(spline)

    findings = compare_revisions(old, new)

    assert not any(f.code == "REV010" for f in findings)
    assert any(f.code == "REV006" for f in findings)

def test_different_drawing_numbers_raise_identity_warning():
    old = revision_features(make_drawing(drawing_no="BRK-001"))
    new = revision_features(make_drawing(drawing_no="BRK-002"))

    findings = compare_revisions(old, new)

    assert any(
        f.code == "REV011"
        and f.title == "Drawing identity mismatch"
        for f in findings
    )


def test_same_drawing_number_has_no_identity_warning():
    old = revision_features(make_drawing(drawing_no="BRK-001"))
    new = revision_features(make_drawing(drawing_no="BRK-001", revision="B"))

    findings = compare_revisions(old, new)

    assert not any(f.code == "REV011" for f in findings)


def test_missing_drawing_number_does_not_raise_identity_warning():
    old = revision_features(make_drawing(drawing_no=""))
    new = revision_features(make_drawing(drawing_no="BRK-001"))

    findings = compare_revisions(old, new)

    assert not any(f.code == "REV011" for f in findings)