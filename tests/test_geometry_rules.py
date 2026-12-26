"""Regression coverage for the existing G geometry findings."""

import math

import pytest

from drawing_checker.engine import load_config, verify
from drawing_checker.geometry import run_geometry
from drawing_checker.models import (
    ArcInfo,
    CircleInfo,
    DimInfo,
    DrawingData,
    LineInfo,
    PointInfo,
    PolylineInfo,
    TextInfo,
)


@pytest.fixture(scope="module")
def cfg():
    return load_config()


def drawing(**kwargs):
    return DrawingData(path="geometry-regression.dxf", **kwargs)


def finding_codes(data, cfg):
    return {finding.code for finding in run_geometry(data, cfg, "bracket")}


def dimension(
    *,
    dtype="linear",
    measurement=10.0,
    text_override=None,
    key_points=(),
    display_text="10",
    text_bbox=None,
    pos=(0.0, 0.0),
    angle=0.0,
):
    return DimInfo(
        dtype=dtype,
        measurement=measurement,
        text_override=text_override,
        pos=pos,
        key_points=key_points,
        display_text=display_text,
        text_bbox=text_bbox,
        angle=angle,
    )


def polyline(vertices, *, closed=False, bulges=None, layer="OUTLINE"):
    return PolylineInfo(
        vertices=vertices,
        closed=closed,
        bulges=bulges or [0.0] * len(vertices),
        layer=layer,
    )


@pytest.mark.parametrize(
    ("code", "data"),
    [
        ("G001", drawing(circles=[CircleInfo((50, 50), 5, "OUTLINE")])),
        (
            "G002",
            drawing(dims=[dimension(measurement=10, text_override="20")]),
        ),
        (
            "G003",
            drawing(dims=[
                dimension(key_points=((0, 0), (10, 0), (10, 5))),
                dimension(key_points=((1, 1), (10, 0), (10, 5))),
            ]),
        ),
        (
            "G004",
            drawing(
                bbox=(0, 0, 100, 60),
                circles=[CircleInfo((5, 5), 5, "OUTLINE")],
            ),
        ),
        (
            "G005",
            drawing(
                bbox=(0, 0, 100, 60),
                circles=[
                    CircleInfo((25, 30), 2, "OUTLINE"),
                    CircleInfo((80, 30), 2, "OUTLINE"),
                ],
            ),
        ),
        ("G006", drawing(lines=[LineInfo((0, 0), (10, 0), "OUTLINE")])),
        (
            "G007",
            drawing(lines=[
                LineInfo((0, 0), (10, 0), "PART"),
                LineInfo((10, 0), (0, 0), "PART"),
            ]),
        ),
        (
            "G008",
            drawing(lines=[
                LineInfo((0, 0), (10, 0), "PART"),
                LineInfo((5, 0), (15, 0), "PART"),
            ]),
        ),
        ("G009", drawing(lines=[LineInfo((1, 1), (1, 1), "PART")])),
        ("G010", drawing(lines=[LineInfo((0, 0), (10, 0), "OUTLINE")])),
        (
            "G011",
            drawing(polylines=[
                polyline([(0, 0), (10, 0), (10, 10)]),
                polyline([(0, 0), (10, 0), (10, 10)]),
            ]),
        ),
        (
            "G012",
            drawing(arcs=[
                ArcInfo((0, 0), 5, 0, 90, "PART"),
                ArcInfo((0, 0), 5, 0, 90, "PART"),
            ]),
        ),
        (
            "G013",
            drawing(circles=[
                CircleInfo((0, 0), 5, "PART"),
                CircleInfo((0, 0), 5, "PART"),
            ]),
        ),
        (
            "G014",
            drawing(circles=[
                CircleInfo((0, 0), 5, "PART"),
                CircleInfo((8, 0), 5, "PART"),
            ]),
        ),
        (
            "G015",
            drawing(points=[
                PointInfo((2, 3), "PART"),
                PointInfo((2, 3), "PART"),
            ]),
        ),
        (
            "G016",
            drawing(texts=[
                TextInfo("NOTE", (2, 3), layer="PART"),
                TextInfo("NOTE", (2, 3), layer="PART"),
            ]),
        ),
        (
            "G017",
            drawing(
                source="image",
                texts=[
                    TextInfo("first", (0, 0), bbox=(0, 0, 10, 10)),
                    TextInfo("second", (2, 2), bbox=(2, 2, 8, 8)),
                ],
            ),
        ),
        (
            "G018",
            drawing(
                bbox=(0, 0, 10, 10),
                texts=[TextInfo("NOTE", (11, 5), layer="PART")],
            ),
        ),
        (
            "G019",
            drawing(dims=[
                dimension(measurement=10, key_points=((0, 0), (0, 0), (10, 0))),
                dimension(measurement=11, key_points=((1, 1), (0, 0), (10, 0))),
            ]),
        ),
        (
            "G020",
            drawing(dims=[
                dimension(
                    measurement=10,
                    key_points=((0, 0), (0, 0), (10, 0)),
                    text_bbox=(1, 1, 5, 3),
                ),
                dimension(
                    measurement=20,
                    key_points=((0, 0), (0, 10), (10, 10)),
                    text_bbox=(2, 2, 6, 4),
                ),
            ]),
        ),
        (
            "G021",
            drawing(
                bbox=(0, 0, 10, 10),
                dims=[dimension(text_bbox=(9, 2, 11, 4))],
            ),
        ),
        ("G022", drawing(dims=[dimension(display_text="", text_override=None)])),
        (
            "G023",
            drawing(dims=[dimension(measurement=math.nan, display_text="10")]),
        ),
        (
            "G024",
            drawing(dims=[
                dimension(measurement=10, key_points=((0, 0), (0, 0), (9, 0))),
            ]),
        ),
        (
            "G026",
            drawing(polylines=[
                polyline([(0, 0), (4, 4), (0, 4), (4, 0)]),
            ]),
        ),
        (
            "G027",
            drawing(polylines=[polyline([(0, 0), (0.005, 0), (1, 0)])]),
        ),
        (
            "G028",
            drawing(polylines=[polyline([(0, 0), (0, 0), (1, 0)])]),
        ),
        (
            "G029",
            drawing(polylines=[
                polyline([(0, 0), (1, 0)], closed=True),
            ]),
        ),
        (
            "G030",
            drawing(polylines=[
                polyline([(0, 0), (1, 0), (0, 1), (0, 0)]),
            ]),
        ),
        (
            "G031",
            drawing(polylines=[
                polyline([(0, 0), (1, 0), (2, 0)], closed=True),
            ]),
        ),
        (
            "G032",
            drawing(polylines=[
                polyline([(0, 0), (1, 0), (1, 1)], bulges=[math.nan, 0, 0]),
            ]),
        ),
        (
            "G033",
            drawing(polylines=[
                polyline([(0, 0), (1, 0), (0.005, 0.005), (2, 1)]),
            ]),
        ),
        (
            "G034",
            drawing(polylines=[polyline([(0, 0), (1, 0), (2, 0.005)])]),
        ),
        (
            "G035",
            drawing(polylines=[polyline([(0, 0), (0.1, 0), (10, 0), (20, 0)])]),
        ),
        (
            "G036",
            drawing(polylines=[
                polyline(
                    [
                        (0, 0),
                        (1000, 0),
                        (1000, 0.01),
                        (0.01, 0.01),
                        (0.01, 1000),
                        (0, 1000),
                    ],
                    closed=True,
                ),
            ]),
        ),
        (
            "G037",
            drawing(polylines=[
                polyline([
                    (0 if i % 2 == 0 else 10, i * 0.001)
                    for i in range(25)
                ]),
            ]),
        ),
        (
            "G038",
            drawing(polylines=[
                polyline([(0, 0), (10, 0), (0.005, 0)]),
            ]),
        ),
        (
            "G039",
            drawing(polylines=[
                polyline([(float(i), 0) for i in range(102)]),
            ]),
        ),
        (
            "G040",
            drawing(polylines=[
                polyline([(0, 0), (1, 0), (2, 0), (3, 0), (4, 0), (34, 0)]),
            ]),
        ),
        (
            "G041",
            drawing(polylines=[
                polyline([(0, 0), (100, 0), (100, 1), (0, 1)], closed=True),
            ]),
        ),
    ],
)
def test_existing_geometry_rule_findings_are_preserved(code, data, cfg):
    assert code in finding_codes(data, cfg)


def test_geometry_rules_do_not_apply_straight_segment_checks_to_bulges(cfg):
    curved = drawing(polylines=[
        polyline(
            [(0, 0), (1, 0), (1, 1), (0, 1)],
            closed=True,
            bulges=[0.5, 0, 0, 0],
        ),
    ])

    codes = finding_codes(curved, cfg)

    assert "G026" not in codes
    assert "G031" not in codes
    assert "G036" not in codes
    assert "G041" not in codes


def test_existing_narrow_clearance_rule_g042_is_preserved(cfg):
    data = drawing(polylines=[
        polyline(
            [
                (0, 0),
                (10, 0),
                (10, 10),
                (5.005, 10),
                (5.005, 1),
                (4.995, 1),
                (4.995, 10),
                (0, 10),
            ],
            closed=True,
        ),
    ])

    assert "G042" in finding_codes(data, cfg)


def test_extraction_skip_warning_g025_is_preserved(cfg):
    data = drawing(notes=["Skipped DIMENSION: unsupported entity data"])

    _, findings, _ = verify("unused.dxf", cfg=cfg, data=data)

    assert "G025" in {finding.code for finding in findings}
