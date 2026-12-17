
from types import SimpleNamespace

from drawing_checker.models import DimInfo
from drawing_checker.geometry import run_geometry


CFG = {
    "match_tolerance": 0.01,
    "outline_layers": ["OUTLINE", "0", "VISIBLE"],
    "categories": {
        "default": {}
    },
}



def make_data(
    source="dxf",
    display_text=None,
    text_override=None,
    space="model",
    key_points=(),
    measurement=10.0,
    angle=0.0,
):
    dim = DimInfo(
        dtype="linear",
        measurement=measurement,
        text_override=text_override,
        pos=(10.0, 5.0),
        key_points=key_points,
        display_text=display_text,
        text_bbox=None,
        space=space,
        angle=angle,
    )

    return SimpleNamespace(
        source=source,
        dims=[dim],
        circles=[],
        lines=[],
        arcs=[],
        polylines=[],
        points=[],
        texts=[],
        bbox=None,
    )


def get_g022(data):
    findings = run_geometry(data, CFG, "default")
    return [finding for finding in findings if finding.code == "G022"]


def test_g022_detects_missing_rendered_annotation():
    data = make_data(display_text=None)

    findings = get_g022(data)

    assert len(findings) == 1
    assert findings[0].severity == "SUGGESTION"


def test_g022_ignores_readable_rendered_annotation():
    data = make_data(display_text="10.00")

    assert get_g022(data) == []


def test_g022_ignores_blank_rendered_annotation():
    data = make_data(display_text="   ")

    assert len(get_g022(data)) == 1


def test_g022_ignores_paper_space_dimension():
    data = make_data(display_text=None, space="paper")

    assert get_g022(data) == []


def test_g022_ignores_non_dxf_sources():
    data = make_data(source="pdf", display_text=None)

    assert get_g022(data) == []

def test_g022_flags_custom_text_when_rendered_annotation_is_missing():
    data = make_data(
        display_text=None,
        text_override="CUSTOM",
    )

    findings = get_g022(data)

    assert len(findings) == 1
    assert findings[0].code == "G022"
    assert findings[0].severity == "SUGGESTION"
    assert "CUSTOM" in findings[0].evidence

def test_g022_detects_missing_annotation_from_actual_dxf(
    tmp_path,
    monkeypatch,
):
    import ezdxf
    from drawing_checker import extractor

    # Create a real DXF containing a linear dimension.
    doc = ezdxf.new("R2010")
    msp = doc.modelspace()

    dim = msp.add_linear_dim(
        base=(5, 5),
        p1=(0, 0),
        p2=(10, 0),
        angle=0,
    )
    dim.render()

    dxf_path = tmp_path / "missing_annotation.dxf"
    doc.saveas(dxf_path)

    # Simulate an unavailable rendered annotation.
    monkeypatch.setattr(
        extractor,
        "_extract_dimension_annotation",
        lambda entity: (None, None),
    )

    # Run actual DXF extraction.
    data = extractor.extract(str(dxf_path))

    assert len(data.dims) == 1
    assert data.dims[0].display_text is None

    # Run geometry checks on extracted data.
    findings = get_g022(data)

    assert len(findings) == 1
    assert findings[0].code == "G022"
    assert findings[0].severity == "SUGGESTION"

def test_g023_detects_missing_measurement():
    from drawing_checker.geometry import _find_dimensions_without_measurement

    data = make_data()
    data.dims[0].measurement = None

    assert len(_find_dimensions_without_measurement(data)) == 1


def test_g023_detects_nan_measurement():
    from drawing_checker.geometry import _find_dimensions_without_measurement

    data = make_data()
    data.dims[0].measurement = float("nan")

    assert len(_find_dimensions_without_measurement(data)) == 1


def test_g023_detects_infinite_measurement():
    from drawing_checker.geometry import _find_dimensions_without_measurement

    data = make_data()
    data.dims[0].measurement = float("inf")

    assert len(_find_dimensions_without_measurement(data)) == 1


def test_g023_ignores_valid_measurement():
    from drawing_checker.geometry import _find_dimensions_without_measurement

    data = make_data(display_text="10.00")

    assert _find_dimensions_without_measurement(data) == []


def test_g023_ignores_unsupported_dimension_type():
    from drawing_checker.geometry import _find_dimensions_without_measurement

    data = make_data()
    data.dims[0].dtype = "other"
    data.dims[0].measurement = None

    assert _find_dimensions_without_measurement(data) == []


def test_g023_ignores_paper_space_dimension():
    from drawing_checker.geometry import _find_dimensions_without_measurement

    data = make_data(space="paper")
    data.dims[0].measurement = None

    assert _find_dimensions_without_measurement(data) == []


def test_g023_ignores_non_dxf_sources():
    from drawing_checker.geometry import _find_dimensions_without_measurement

    data = make_data(source="pdf")
    data.dims[0].measurement = None

    assert _find_dimensions_without_measurement(data) == []

def test_g023_is_connected_to_run_geometry():
    from drawing_checker.geometry import run_geometry

    data = make_data(display_text="10.00")
    data.dims[0].measurement = None

    findings = run_geometry(data, CFG, "default")
    g023 = [finding for finding in findings if finding.code == "G023"]

    assert len(g023) == 1
    assert g023[0].severity == "SUGGESTION"
    assert "measurement=None" in g023[0].evidence


def test_g024_detects_linear_measurement_mismatch():
    data = make_data(
        display_text="10.00",
        measurement=12.0,
        key_points=(
            (5.0, 5.0),   # Dimension-line location
            (0.0, 0.0),   # Feature point 1
            (10.0, 0.0),  # Feature point 2
        ),
    )

    findings = run_geometry(data, CFG, "default")
    g024 = [f for f in findings if f.code == "G024"]

    assert len(g024) == 1
    assert g024[0].severity == "WARNING"


def test_g024_ignores_matching_linear_measurement():
    data = make_data(
        display_text="10.00",
        measurement=10.0,
        key_points=(
            (5.0, 5.0),
            (0.0, 0.0),
            (10.0, 0.0),
        ),
    )

    findings = run_geometry(data, CFG, "default")
    g024 = [f for f in findings if f.code == "G024"]

    assert g024 == []


def test_g024_ignores_incomplete_feature_points():
    data = make_data(
        display_text="10.00",
        measurement=12.0,
        key_points=((5.0, 5.0),),
    )

    findings = run_geometry(data, CFG, "default")
    g024 = [f for f in findings if f.code == "G024"]

    assert g024 == []


def test_g024_ignores_paper_space_dimension():
    data = make_data(
        space="paper",
        measurement=12.0,
        key_points=((5.0, 5.0), (0.0, 0.0), (10.0, 0.0)),
    )

    findings = run_geometry(data, CFG, "default")

    assert not [f for f in findings if f.code == "G024"]


def test_g024_ignores_non_dxf_source():
    data = make_data(
        source="pdf",
        measurement=12.0,
        key_points=((5.0, 5.0), (0.0, 0.0), (10.0, 0.0)),
    )

    findings = run_geometry(data, CFG, "default")

    assert not [f for f in findings if f.code == "G024"]


def test_g024_ignores_aligned_dimension():
    data = make_data(
        measurement=12.0,
        key_points=((5.0, 5.0), (0.0, 0.0), (10.0, 0.0)),
    )
    data.dims[0].dtype = "aligned"

    findings = run_geometry(data, CFG, "default")

    assert not [f for f in findings if f.code == "G024"]


def test_g024_ignores_non_finite_measurement():
    data = make_data(
        measurement=float("nan"),
        key_points=((5.0, 5.0), (0.0, 0.0), (10.0, 0.0)),
    )

    findings = run_geometry(data, CFG, "default")

    assert not [f for f in findings if f.code == "G024"]



def test_g024_calculates_diagonal_distance():
    import math

    angle = math.degrees(math.atan2(4.0, 3.0))

    data = make_data(
        measurement=5.0,
        angle=angle,
        key_points=((5.0, 5.0), (0.0, 0.0), (3.0, 4.0)),
    )

    findings = run_geometry(data, CFG, "default")

    assert not [f for f in findings if f.code == "G024"]


def test_g024_detects_mismatch_from_actual_dxf(tmp_path):
    import ezdxf
    from drawing_checker import extractor

    # Create an actual DXF with a linear dimension.
    doc = ezdxf.new("R2010")
    msp = doc.modelspace()

    dim = msp.add_linear_dim(
        base=(5, 5),
        p1=(0, 0),
        p2=(10, 0),
        angle=0,
    )
    dim.render()

    dxf_path = tmp_path / "g024_mismatch.dxf"
    doc.saveas(dxf_path)

    # Extract the real dimension data.
    data = extractor.extract(str(dxf_path))

    assert len(data.dims) == 1

    extracted_dim = data.dims[0]

    # Confirm extraction produced the expected feature points.
    assert len(extracted_dim.key_points) >= 3
    assert extracted_dim.measurement is not None

    # Simulate a mismatch while preserving extracted DXF geometry.
    extracted_dim.measurement = 12.0

    findings = run_geometry(data, CFG, "default")
    g024 = [f for f in findings if f.code == "G024"]

    assert len(g024) == 1
    assert g024[0].severity == "WARNING"
    assert "12" in g024[0].evidence
    assert "10" in g024[0].evidence

def test_g024_handles_actual_dxf_dimension_angles(tmp_path):
    import ezdxf
    from drawing_checker import extractor

    angles = (0, 30, 45, 90)

    for angle in angles:
        doc = ezdxf.new("R2010")
        msp = doc.modelspace()

        dim = msp.add_linear_dim(
            base=(5, 5),
            p1=(0, 0),
            p2=(10, 10),
            angle=angle,
        )
        dim.render()

        dxf_path = tmp_path / f"g024_angle_{angle}.dxf"
        doc.saveas(dxf_path)

        data = extractor.extract(str(dxf_path))

        assert len(data.dims) == 1

        extracted_dim = data.dims[0]

        # Verify the dimension angle was extracted correctly.
        assert extracted_dim.angle == angle

        # The original DXF measurement should match its projection.
        findings = run_geometry(data, CFG, "default")
        assert not [f for f in findings if f.code == "G024"]

        # Introduce a mismatch and verify G024 detects it.
        extracted_dim.measurement += 2.0

        findings = run_geometry(data, CFG, "default")
        g024 = [f for f in findings if f.code == "G024"]

        assert len(g024) == 1
        assert g024[0].severity == "WARNING"

def test_g024_handles_actual_aligned_dxf(tmp_path):
    import ezdxf
    from drawing_checker import extractor

    doc = ezdxf.new("R2010")
    msp = doc.modelspace()

    dim = msp.add_aligned_dim(
        p1=(0, 0),
        p2=(3, 4),
        distance=2,
    )
    dim.render()

    dxf_path = tmp_path / "g024_aligned.dxf"
    doc.saveas(dxf_path)

    data = extractor.extract(str(dxf_path))

    assert len(data.dims) == 1

    extracted_dim = data.dims[0]

    assert extracted_dim.dtype == "linear"
    assert abs(extracted_dim.measurement - 5.0) < 0.01

    # Correct aligned measurement should not trigger G024.
    findings = run_geometry(data, CFG, "default")
    assert not [f for f in findings if f.code == "G024"]

    # Incorrect measurement should trigger G024.
    extracted_dim.measurement = 8.0

    findings = run_geometry(data, CFG, "default")
    g024 = [f for f in findings if f.code == "G024"]

    assert len(g024) == 1
    assert g024[0].severity == "WARNING"
