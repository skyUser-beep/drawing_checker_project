
from dataclasses import dataclass, asdict
from typing import Dict, List
import json
import math


@dataclass
class DrawingFingerprint:
    drawing_number: str
    revision: str
    approval_status: str
    component_category: str
    material: str
    units: str

    overall_dimensions: Dict[str, float]
    hole_diameters: List[float]
    hole_spacing: List[float]

    source_path: str = ""

    def to_dict(self):
        return asdict(self)

    def to_json(self):
        return json.dumps(self.to_dict(), indent=2)


def _valid_positive_number(value):
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None

    if not math.isfinite(number) or number <= 0:
        return None

    return number


def create_fingerprint(payload):
    """
    Convert normalized drawing information into
    a historical drawing fingerprint.

    payload must contain the fields documented
    in the example below.
    """

    units = str(payload.get("units", "")).lower().strip()

    if units not in ("mm", "inch"):
        raise ValueError("Drawing units must be mm or inch")

    factor = 25.4 if units == "inch" else 1.0

    dimensions = {}

    for name, value in payload.get(
        "overall_dimensions", {}
    ).items():

        number = _valid_positive_number(value)

        if number is not None:
            dimensions[str(name)] = number * factor

    hole_diameters = []

    for value in payload.get("hole_diameters", []):
        number = _valid_positive_number(value)

        if number is not None:
            hole_diameters.append(number * factor)

    hole_spacing = []

    for value in payload.get("hole_spacing", []):
        number = _valid_positive_number(value)

        if number is not None:
            hole_spacing.append(number * factor)

    status = str(
        payload.get("approval_status", "")
    ).lower().strip()

    if status not in ("approved", "unapproved", "pending"):
        raise ValueError("Invalid approval status")

    return DrawingFingerprint(
        drawing_number=str(payload.get("drawing_number", "")),
        revision=str(payload.get("revision", "")),
        approval_status=status,
        component_category=str(
            payload.get("component_category", "")
        ).lower().strip(),
        material=str(
            payload.get("material", "")
        ).lower().strip(),
        units="mm",
        overall_dimensions=dimensions,
        hole_diameters=hole_diameters,
        hole_spacing=hole_spacing,
        source_path=str(payload.get("source_path", ""))
    )
