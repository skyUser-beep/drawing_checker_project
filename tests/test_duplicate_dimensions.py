
from drawing_checker.models import DrawingData, DimInfo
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


def get_g003(data):
    findings = run_geometry(data, CFG, "default")
    return [f for f in findings if f.code == "G003"]

def get_g002(data):
    findings = run_geometry(data, CFG, "default")
    return [f for f in findings if f.code == "G002"]

def get_g019(data):
    findings = run_geometry(data, CFG, "default")
    return [f for f in findings if f.code == "G019"]

def get_g020(data):
    findings = run_geometry(data, CFG, "default")
    return [f for f in findings if f.code == "G020"]

def get_g021(data):
    findings = run_geometry(data, CFG, "default")
    return [f for f in findings if f.code == "G021"]

def make_dimension(
    dtype,
    key_points,
    pos=(0, 0),
    measurement=10.0,
    text_override=None,
    display_text=None,
    text_bbox=None,
    space="model",
):
    return DimInfo(
        dtype=dtype,
        measurement=measurement,
        text_override=text_override,
        pos=pos,
        key_points=key_points,
        display_text=display_text,
        text_bbox=text_bbox,
        space=space,
    )


def test_duplicate_dimensions_same_geometry():
    data = DrawingData(
        path="duplicate_dimensions.dxf",
        dims=[
            make_dimension("linear", ((0, 0), (10, 0))),
            make_dimension("linear", ((0, 0), (10, 0))),
        ],
    )

    assert len(get_g003(data)) == 1


def test_dimensions_within_tolerance_are_duplicates():
    data = DrawingData(
        path="within_tolerance.dxf",
        dims=[
            make_dimension("linear", ((0, 0), (10, 0))),
            make_dimension("linear", ((0.005, 0), (10.005, 0))),
        ],
    )

    assert len(get_g003(data)) == 1


def test_dimensions_outside_tolerance_are_not_duplicates():
    data = DrawingData(
        path="outside_tolerance.dxf",
        dims=[
            make_dimension("linear", ((0, 0), (10, 0))),
            make_dimension("linear", ((0.02, 0), (10.02, 0))),
        ],
    )

    assert not get_g003(data)


def test_different_dimension_types_are_not_duplicates():
    data = DrawingData(
        path="different_types.dxf",
        dims=[
            make_dimension("linear", ((0, 0), (10, 0))),
            make_dimension("aligned", ((0, 0), (10, 0))),
        ],
    )

    assert not get_g003(data)


def test_different_point_counts_are_not_duplicates():
    data = DrawingData(
        path="different_point_counts.dxf",
        dims=[
            make_dimension("linear", ((0, 0), (10, 0))),
            make_dimension("linear", ((0, 0), (10, 0), (5, 5))),
        ],
    )

    assert not get_g003(data)


def test_empty_key_points_are_ignored():
    data = DrawingData(
        path="empty_key_points.dxf",
        dims=[
            make_dimension("linear", ()),
            make_dimension("linear", ()),
        ],
    )

    assert not get_g003(data)


def test_duplicate_dimension_is_warning():
    data = DrawingData(
        path="warning.dxf",
        dims=[
            make_dimension("linear", ((0, 0), (10, 0))),
            make_dimension("linear", ((0, 0), (10, 0))),
        ],
    )

    findings = get_g003(data)

    assert findings[0].severity == "WARNING"

def test_duplicate_dimensions_with_different_text_positions():
    data = DrawingData(
        path="different_text_positions.dxf",
        dims=[
            make_dimension(
                "linear",
                ((0, 5), (0, 0), (10, 0)),
                pos=(5, 5),
            ),
            make_dimension(
                "linear",
                ((0, 8), (0, 0), (10, 0)),
                pos=(5, 8),
            ),
        ],
    )

    assert len(get_g003(data)) == 1

def test_same_feature_with_different_measurements_is_not_normal_duplicate():
    first = make_dimension(
        "linear",
        ((0, 5), (0, 0), (10, 0)),
    )

    second = make_dimension(
        "linear",
        ((0, 8), (0, 0), (10, 0)),
    )
    second.measurement = 12.0

    data = DrawingData(
        path="conflicting_measurements.dxf",
        dims=[first, second],
    )

    assert not get_g003(data)

def test_dimension_override_mismatch_is_detected():
    data = DrawingData(
        path="override_mismatch.dxf",
        dims=[
            make_dimension(
                "linear",
                ((0, 5), (0, 0), (10, 0)),
                measurement=10.0,
                text_override="12",
            )
        ],
    )

    assert len(get_g002(data)) == 1


def test_matching_dimension_override_is_not_flagged():
    data = DrawingData(
        path="matching_override.dxf",
        dims=[
            make_dimension(
                "linear",
                ((0, 5), (0, 0), (10, 0)),
                measurement=10.0,
                text_override="10",
            )
        ],
    )

    assert not get_g002(data)


def test_missing_dimension_override_is_ignored():
    data = DrawingData(
        path="missing_override.dxf",
        dims=[
            make_dimension(
                "linear",
                ((0, 5), (0, 0), (10, 0)),
                measurement=10.0,
            )
        ],
    )

    assert not get_g002(data)

def test_same_linear_feature_with_different_measurements_triggers_g019():
    data = DrawingData(
        path="conflicting_measurements.dxf",
        dims=[
            make_dimension(
                "linear",
                ((0, 5), (0, 0), (10, 0)),
                measurement=10.0,
            ),
            make_dimension(
                "linear",
                ((0, 8), (0, 0), (10, 0)),
                measurement=12.0,
            ),
        ],
    )

    assert len(get_g019(data)) == 1


def test_same_feature_with_matching_measurements_does_not_trigger_g019():
    data = DrawingData(
        path="matching_measurements.dxf",
        dims=[
            make_dimension("linear", ((0, 5), (0, 0), (10, 0)), measurement=10.0),
            make_dimension("linear", ((0, 8), (0, 0), (10, 0)), measurement=10.0),
        ],
    )

    assert not get_g019(data)


def test_different_features_do_not_trigger_g019():
    data = DrawingData(
        path="different_features.dxf",
        dims=[
            make_dimension("linear", ((0, 5), (0, 0), (10, 0)), measurement=10.0),
            make_dimension("linear", ((0, 8), (0, 0), (20, 0)), measurement=12.0),
        ],
    )

    assert not get_g019(data)


def test_missing_measurement_does_not_trigger_g019():
    data = DrawingData(
        path="missing_measurement.dxf",
        dims=[
            make_dimension("linear", ((0, 5), (0, 0), (10, 0)), measurement=10.0),
            make_dimension("linear", ((0, 8), (0, 0), (10, 0)), measurement=None),
        ],
    )

    assert not get_g019(data)

def test_measurements_within_tolerance_do_not_trigger_g019():
    data = DrawingData(
        path="measurement_tolerance.dxf",
        dims=[
            make_dimension(
                "linear",
                ((0, 5), (0, 0), (10, 0)),
                measurement=10.0,
            ),
            make_dimension(
                "linear",
                ((0, 8), (0, 0), (10, 0)),
                measurement=10.005,
            ),
        ],
    )

    assert not get_g019(data)

def test_overlapping_dimension_annotations_trigger_g020():
    data = DrawingData(
        path="overlapping_annotations.dxf",
        dims=[
            make_dimension(
                "linear", ((0, 0), (10, 0)),
                display_text="10",
                text_bbox=(1, 1, 5, 3),
            ),
            make_dimension(
                "linear", ((0, 5), (10, 5)),
                display_text="20",
                text_bbox=(4, 2, 8, 4),
            ),
        ],
    )

    assert len(get_g020(data)) == 1


def test_separate_dimension_annotations_do_not_trigger_g020():
    data = DrawingData(
        path="separate_annotations.dxf",
        dims=[
            make_dimension(
                "linear", ((0, 0), (10, 0)),
                display_text="10",
                text_bbox=(1, 1, 3, 2),
            ),
            make_dimension(
                "linear", ((0, 5), (10, 5)),
                display_text="20",
                text_bbox=(5, 1, 7, 2),
            ),
        ],
    )

    assert not get_g020(data)


def test_missing_dimension_text_bbox_is_ignored_by_g020():
    data = DrawingData(
        path="missing_bbox.dxf",
        dims=[
            make_dimension(
                "linear", ((0, 0), (10, 0)),
                display_text="10",
                text_bbox=(1, 1, 5, 3),
            ),
            make_dimension(
                "linear", ((0, 5), (10, 5)),
                display_text="20",
                text_bbox=None,
            ),
        ],
    )

    assert not get_g020(data)


def test_touching_dimension_annotation_edges_do_not_trigger_g020():
    data = DrawingData(
        path="touching_annotations.dxf",
        dims=[
            make_dimension(
                "linear", ((0, 0), (10, 0)),
                display_text="10",
                text_bbox=(1, 1, 3, 2),
            ),
            make_dimension(
                "linear", ((0, 5), (10, 5)),
                display_text="20",
                text_bbox=(3, 1, 5, 2),
            ),
        ],
    )

    assert not get_g020(data)


def test_identical_dimension_geometry_is_not_reported_as_g020():
    data = DrawingData(
        path="duplicate_dimension_annotations.dxf",
        dims=[
            make_dimension(
                "linear", ((0, 0), (10, 0)),
                display_text="10",
                text_bbox=(1, 1, 5, 3),
            ),
            make_dimension(
                "linear", ((0, 0), (10, 0)),
                display_text="10",
                text_bbox=(2, 1, 6, 3),
            ),
        ],
    )

    assert not get_g020(data)

def test_g021_detects_dimension_annotation_outside_boundary():
    data = DrawingData(
        path="outside_dimension.dxf",
        source="dxf",
        bbox=(0, 0, 100, 100),
        dims=[
            make_dimension(
                "linear",
                ((0, 0), (10, 0)),
                display_text="10",
                text_bbox=(95, 95, 100.02, 100.5),
            ),
        ],
    )

    findings = get_g021(data)

    assert len(findings) == 1
    assert findings[0].severity == "SUGGESTION"


def test_g021_ignores_dimension_annotation_inside_boundary():
    data = DrawingData(
        path="inside_dimension.dxf",
        source="dxf",
        bbox=(0, 0, 100, 100),
        dims=[
            make_dimension(
                "linear",
                ((0, 0), (10, 0)),
                display_text="10",
                text_bbox=(20, 20, 30, 25),
            ),
        ],
    )

    assert not get_g021(data)


def test_g021_ignores_paper_space_dimensions():
    data = DrawingData(
        path="paper_dimension.dxf",
        source="dxf",
        bbox=(0, 0, 100, 100),
        dims=[
            make_dimension(
                "linear",
                ((0, 0), (10, 0)),
                display_text="10",
                text_bbox=(110, 110, 120, 120),
                space="paper",
            ),
        ],
    )

    assert not get_g021(data)


def test_g021_ignores_missing_annotation_bbox():
    data = DrawingData(
        path="missing_bbox.dxf",
        source="dxf",
        bbox=(0, 0, 100, 100),
        dims=[
            make_dimension(
                "linear",
                ((0, 0), (10, 0)),
                display_text="10",
                text_bbox=None,
            ),
        ],
    )

    assert not get_g021(data)


def test_g021_respects_boundary_tolerance():
    data = DrawingData(
        path="tolerance_dimension.dxf",
        source="dxf",
        bbox=(0, 0, 100, 100),
        dims=[
            make_dimension(
                "linear",
                ((0, 0), (10, 0)),
                display_text="10",
                text_bbox=(95, 95, 100.005, 100.005),
            ),
        ],
    )

    assert not get_g021(data)