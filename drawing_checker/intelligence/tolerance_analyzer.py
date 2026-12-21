"""Parse and conservatively validate explicit tolerance text on CAD dimensions."""
from __future__ import annotations

import re
from dataclasses import dataclass

from ..models import Finding

_NUMBER = r"(?:\d+(?:\.\d*)?|\.\d+)"
_SYMMETRIC = re.compile(rf"(?:±|\+/-)\s*(?P<value>[+-]?{_NUMBER})")
_BILATERAL = re.compile(
    rf"(?P<upper>[+-]\s*{_NUMBER})\s*/\s*(?P<lower>[+-]\s*{_NUMBER})"
)
_TOLERANCE_MARKER = re.compile(r"±|\+/-")


@dataclass(frozen=True)
class ToleranceSpec:
    """Parsed upper and lower deviations in drawing units."""

    upper: float
    lower: float
    raw: str
    kind: str


def parse_tolerance_annotation(text: str | None) -> ToleranceSpec | None:
    """Parse common symmetric (±0.1) and bilateral (+0.2/-0.1) notation."""
    if not text:
        return None
    symmetric = _SYMMETRIC.search(text)
    if symmetric:
        value = float(symmetric.group("value"))
        if value < 0:
            return ToleranceSpec(-abs(value), abs(value), symmetric.group(0), "invalid_symmetric_sign")
        return ToleranceSpec(value, -value, symmetric.group(0), "symmetric")

    bilateral = _BILATERAL.search(text)
    if bilateral:
        upper = float(re.sub(r"\s+", "", bilateral.group("upper")))
        lower = float(re.sub(r"\s+", "", bilateral.group("lower")))
        return ToleranceSpec(upper, lower, bilateral.group(0), "bilateral")
    return None


def run_tolerance_intelligence(data, cfg=None) -> list[Finding]:
    """Flag only explicit tolerance strings whose signs or syntax are suspect."""
    findings = []
    for index, dimension in enumerate(getattr(data, "dims", ()), start=1):
        candidates = [
            value for value in (
                getattr(dimension, "display_text", None),
                getattr(dimension, "text_override", None),
            ) if value
        ]
        if not candidates:
            continue

        raw_text = " | ".join(str(value) for value in candidates)
        spec = parse_tolerance_annotation(raw_text)
        if spec is None:
            if _TOLERANCE_MARKER.search(raw_text):
                findings.append(Finding(
                    "WARNING",
                    "TI001",
                    "Tolerance notation needs manual review",
                    f"The tolerance text '{raw_text}' contains a tolerance marker, but its numeric value could not be parsed reliably.",
                    location=getattr(dimension, "pos", None),
                    evidence=f"dimension_index={index}; text={raw_text}",
                    issue_id=f"TI001-{index:04d}",
                    suggested_verification="Inspect the original dimension and confirm its upper and lower tolerance values.",
                ))
            continue

        invalid = spec.kind == "invalid_symmetric_sign" or spec.upper < 0 or spec.lower > 0
        if invalid:
            findings.append(Finding(
                "WARNING",
                "TI002",
                "Tolerance deviation signs need review",
                (
                    f"The tolerance annotation '{spec.raw}' has upper deviation "
                    f"{spec.upper:g} and lower deviation {spec.lower:g}. Check that "
                    "the positive/negative deviations follow the applicable drawing standard."
                ),
                location=getattr(dimension, "pos", None),
                evidence=f"dimension_index={index}; upper={spec.upper:g}; lower={spec.lower:g}",
                issue_id=f"TI002-{index:04d}",
                suggested_verification="Verify the tolerance in the source CAD dimension and the company's applicable standard.",
            ))
    return findings
