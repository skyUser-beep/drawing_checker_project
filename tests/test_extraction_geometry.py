
import ezdxf

from drawing_checker.extractor import extract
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

def test_extracts_line_arc_and_polylines(tmp_path):
    doc = ezdxf.new("R2010")
    msp = doc.modelspace()

    msp.add_line((0, 0), (100, 0), dxfattribs={"layer": "OUTLINE"})

    msp.add_circle(
        center=(25, 25),
        radius=8,
        dxfattribs={"layer": "HOLES"}
    )

    msp.add_point(
        (40, 40),
        dxfattribs={"layer": "REFERENCE"}
    )

    msp.add_arc(
        center=(50, 50),
        radius=20,
        start_angle=0,
        end_angle=90
    )

    msp.add_lwpolyline(
        [(0, 0), (100, 0), (100, 50), (0, 50)],
        close=True,
        dxfattribs={"layer": "OUTLINE"}
    )

    msp.add_polyline2d(
        [(10, 10), (30, 10), (30, 30)],
        dxfattribs={"layer": "DETAIL"}
    )

    path = tmp_path / "geometry_test.dxf"
    doc.saveas(path)

    data = extract(str(path))
    assert len(data.circles) == 1
    assert data.circles[0].center == (25.0, 25.0)
    assert data.circles[0].radius == 8.0
    assert data.circles[0].layer == "HOLES"

    assert len(data.points) == 1
    assert data.points[0].location == (40.0, 40.0)
    assert data.points[0].layer == "REFERENCE"
    assert len(data.lines) == 1
    assert len(data.arcs) == 1
    assert len(data.polylines) == 2

    assert data.lines[0].start == (0.0, 0.0)
    assert data.lines[0].end == (100.0, 0.0)

    assert data.arcs[0].radius == 20.0

    assert data.polylines[0].closed is True
    assert data.polylines[1].closed is False

    assert data.bbox is not None

def test_text_space_is_preserved(tmp_path):
    doc = ezdxf.new("R2010")
    msp = doc.modelspace()

    msp.add_text(
        "MODEL NOTE",
        dxfattribs={"insert": (20, 20), "layer": "NOTES"}
    )

    layout = doc.layouts.get("Layout1")
    layout.add_text(
        "PAPER NOTE",
        dxfattribs={"insert": (10, 10), "layer": "TITLE"}
    )

    path = tmp_path / "text_space_test.dxf"
    doc.saveas(path)

    data = extract(str(path))

    model_text = next(t for t in data.texts if t.text == "MODEL NOTE")
    paper_text = next(t for t in data.texts if t.text == "PAPER NOTE")

    assert model_text.space == "model"
    assert paper_text.space == "paper"

def test_g018_detects_text_outside_extracted_dxf_boundary(tmp_path):
    doc = ezdxf.new("R2010")
    msp = doc.modelspace()

    # Actual drawing boundary
    msp.add_lwpolyline(
        [(0, 0), (100, 0), (100, 50), (0, 50)],
        close=True,
        dxfattribs={"layer": "OUTLINE"}
    )

    # Text inside the boundary
    msp.add_text(
        "INSIDE NOTE",
        dxfattribs={"insert": (20, 20), "layer": "NOTES"}
    )

    # Text outside the boundary
    msp.add_text(
        "OUTSIDE NOTE",
        dxfattribs={"insert": (120, 20), "layer": "NOTES"}
    )

    path = tmp_path / "g018_integration_test.dxf"
    doc.saveas(path)

    # Run the real extraction pipeline
    data = extract(str(path))

    # Confirm that the actual DXF boundary was extracted
    assert data.bbox is not None

    # Run geometry checks
    findings = run_geometry(data, CFG, "default")

    for i, d in enumerate(data.dims, start=1):
        print(f"\nDimension {i}")
        print("Display text:", d.display_text)
        print("Text bbox:", d.text_bbox)

    g018_findings = [
        finding for finding in findings
        if finding.code == "G018"
    ]

    # Only the outside text should be detected
    assert len(g018_findings) == 1
    assert "OUTSIDE NOTE" in g018_findings[0].message
    assert g018_findings[0].severity == "SUGGESTION"

def test_g019_detects_conflicting_dimensions_from_extracted_dxf(tmp_path):
    doc = ezdxf.new("R2010")
    msp = doc.modelspace()

    # Same feature: endpoints (0, 0) and (10, 0)
    dim1 = msp.add_linear_dim(
        base=(0, 5),
        p1=(0, 0),
        p2=(10, 0),
    )
    dim1.render()

    dim2 = msp.add_linear_dim(
        base=(0, 5.5),
        p1=(0, 0),
        p2=(10, 0),
    )
    dim2.render()

    path = tmp_path / "g019_conflicting_dimensions.dxf"
    doc.saveas(path)

    # Real DXF extraction
    data = extract(str(path))

    assert len(data.dims) == 2

    # Both dimensions should measure the same feature.
    assert data.dims[0].measurement == 10.0
    assert data.dims[1].measurement == 10.0

    # Now modify the second extracted measurement to simulate
    # conflicting extracted dimension data.
    data.dims[1].measurement = 12.0

    findings = run_geometry(data, CFG, "default")
    g019 = [f for f in findings if f.code == "G019"]

    assert len(g019) == 1
    assert g019[0].severity == "WARNING"


def test_g020_detects_overlapping_annotations_from_extracted_dxf(tmp_path):
    doc = ezdxf.new("R2010")
    msp = doc.modelspace()

    # Two different features with closely placed dimension annotations.
    dim1 = msp.add_linear_dim(
        base=(0, 5),
        p1=(0, 0),
        p2=(10, 0),
    )
    dim1.render()

    dim2 = msp.add_linear_dim(
        base=(0, 5.5),
        p1=(1, 0),
        p2=(11, 0),
    )
    dim2.render()

    path = tmp_path / "g020_overlapping_annotations.dxf"
    doc.saveas(path)

    # Run the real DXF extraction pipeline.
    data = extract(str(path))

    assert len(data.dims) == 2

    # Confirm both rendered dimension annotations were extracted.
    assert all(d.display_text for d in data.dims)
    assert all(d.text_bbox is not None for d in data.dims)

    for i, d in enumerate(data.dims, start=1):
        print(f"\nDimension {i}")
        print("Display text:", d.display_text)
        print("Text bbox:", d.text_bbox)
        
    findings = run_geometry(data, CFG, "default")
    g020 = [f for f in findings if f.code == "G020"]

    assert len(g020) >= 1
    assert all(f.severity == "WARNING" for f in g020)

def test_g021_detects_outside_dimension_annotation_from_extracted_dxf(
    tmp_path,
):
    doc = ezdxf.new("R2010")
    msp = doc.modelspace()

    # Drawing outline: 0 to 100 in both directions.
    msp.add_lwpolyline(
        [(0, 0), (100, 0), (100, 100), (0, 100)],
        close=True,
        dxfattribs={"layer": "OUTLINE"},
    )

    # Dimension feature and annotation placed above the outline.
    dim = msp.add_linear_dim(
        base=(20, 115),
        p1=(20, 110),
        p2=(40, 110),
    )
    dim.render()

    path = tmp_path / "g021_outside_dimension.dxf"
    doc.saveas(path)

    # Run real DXF extraction.
    data = extract(str(path))

    assert data.bbox is not None
    assert len(data.dims) == 1
    assert data.dims[0].space == "model"
    assert data.dims[0].text_bbox is not None

    print("Drawing boundary:", data.bbox)
    print("Dimension text:", data.dims[0].display_text)
    print("Dimension text bbox:", data.dims[0].text_bbox)

    findings = run_geometry(data, CFG, "default")
    g021 = [f for f in findings if f.code == "G021"]

    assert len(g021) == 1
    assert g021[0].severity == "SUGGESTION"
