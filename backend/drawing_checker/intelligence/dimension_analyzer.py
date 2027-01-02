"""Conservative CAD dimension-integrity checks.

These checks validate information that is explicitly present in DXF entities.
They deliberately do not invent missing design dimensions or infer symmetry.
"""
from __future__ import annotations

import math
from typing import Iterable

from ..models import Finding


def _finite_number(value) -> bool:
    try:
        return value is not None and math.isfinite(float(value))
    except (TypeError, ValueError, OverflowError):
        return False


def _definition_points(dimension) -> tuple[tuple[float, float], ...]:
    """Return usable definition points, ignoring malformed coordinates."""
    points = []
    for point in getattr(dimension, "key_points", ()) or ():
        try:
            x, y = float(point[0]), float(point[1])
        except (TypeError, ValueError, IndexError):
            continue
        if math.isfinite(x) and math.isfinite(y):
            points.append((x, y))
    return tuple(points)


def _expected_linear_measurement(dimension) -> float | None:
    """Calculate endpoint distance for aligned/linear dimensions when possible.

    Extractor stores defpoint, defpoint2 and defpoint3 in key_points. The last
    two are the measured feature points. Linear dimensions are projected onto
    the dimension direction; aligned dimensions use the true point distance.
    """
    points = _definition_points(dimension)
    if len(points) < 3:
        return None
    (x1, y1), (x2, y2) = points[-2], points[-1]
    dx, dy = x2 - x1, y2 - y1
    if dimension.dtype == "aligned":
        return math.hypot(dx, dy)
    if dimension.dtype == "linear":
        if not _finite_number(dimension.angle):
            return None
        angle = math.radians(float(dimension.angle))
        return abs(dx * math.cos(angle) + dy * math.sin(angle))
    return None


def run_dimension_intelligence(data, cfg) -> list[Finding]:
    """Validate native DXF dimension entities without guessing design intent."""
    findings: list[Finding] = []
    tolerance = max(float(cfg.get("match_tolerance", 0.01)), 1e-9)

    for index, dimension in enumerate(getattr(data, "dims", ()), start=1):
        measurement = dimension.measurement
        location = dimension.pos
        label = dimension.display_text or dimension.text_override or f"dimension #{index}"

        if measurement is None or not _finite_number(measurement):
            findings.append(Finding(
                "WARNING", "DI001", "Dimension measurement unavailable",
                f"The CAD dimension '{label}' has no usable native measurement. "
                "Inspect the original dimension entity in CAD.",
                location=location,
                evidence=f"dimension_type={dimension.dtype}; index={index}",
                issue_id=f"DI001-{index:04d}",
            ))
            continue

        value = float(measurement)
        if dimension.dtype in ("linear", "aligned", "diameter", "radius") and value <= 0:
            findings.append(Finding(
                "ERROR", "DI002", "Non-positive dimension measurement",
                f"The {dimension.dtype} dimension '{label}' has a measured value of {value:g}. "
                "Verify the dimension entity and its referenced geometry.",
                location=location,
                evidence=f"measurement={value:g}; dimension_type={dimension.dtype}",
                issue_id=f"DI002-{index:04d}",
            ))
            continue

        expected = _expected_linear_measurement(dimension)
        if expected is not None and abs(expected - value) > tolerance:
            findings.append(Finding(
                "WARNING", "DI003", "Dimension and definition points disagree",
                f"The stored {dimension.dtype} measurement is {value:g}, while its "
                f"definition points imply approximately {expected:g}. Check the dimension "
                "orientation, definition points and displayed annotation in CAD.",
                location=location,
                evidence=(f"stored_measurement={value:g}; "
                          f"definition_point_measurement={expected:g}; tolerance={tolerance:g}"),
                issue_id=f"DI003-{index:04d}",
                suggested_verification="Open the source DXF in CAD and inspect this dimension entity.",
            ))

    return findings
