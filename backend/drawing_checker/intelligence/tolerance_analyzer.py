"""Parse and conservatively validate explicit tolerance text on CAD dimensions."""
from __future__ import annotations

import math
import re
from dataclasses import dataclass

from ..models import Finding

_NUMBER = r"(?:\d+(?:\.\d*)?|\.\d+)"
_SYMMETRIC = re.compile(rf"(?:±|\+/-)\s*(?P<value>[+-]?{_NUMBER})")
_BILATERAL = re.compile(
    rf"(?P<upper>[+-]\s*{_NUMBER})\s*/\s*(?P<lower>[+-]\s*{_NUMBER})"
)
_UNILATERAL = re.compile(rf"(?P<deviation>[+-]\s*{_NUMBER})")
_LIMIT_PAIR = re.compile(rf"(?P<first>{_NUMBER})\s*/\s*(?P<second>{_NUMBER})")
_TOLERANCE_MARKER = re.compile(r"±|\+/-")


@dataclass(frozen=True)
class ToleranceSpec:
    """Parsed upper and lower deviations in drawing units."""

    upper: float
    lower: float
    raw: str
    kind: str


def parse_tolerance_annotation(
    text: str | None,
    nominal: float | None = None,
) -> ToleranceSpec | None:
    """Parse explicit deviations; interpret limit pairs only with a known nominal."""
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

    unilateral = _UNILATERAL.search(text)
    if unilateral:
        deviation = float(re.sub(r"\s+", "", unilateral.group("deviation")))
        if deviation > 0:
            return ToleranceSpec(deviation, 0.0, unilateral.group(0), "unilateral_upper")
        if deviation < 0:
            return ToleranceSpec(0.0, deviation, unilateral.group(0), "unilateral_lower")
        return ToleranceSpec(0.0, 0.0, unilateral.group(0), "unilateral_zero")

    limits = _LIMIT_PAIR.search(text)
    if limits and nominal is not None:
        try:
            reference = float(nominal)
            first = float(limits.group("first"))
            second = float(limits.group("second"))
        except (TypeError, ValueError, OverflowError):
            return None
        low, high = sorted((first, second))
        if (
            all(math.isfinite(value) for value in (reference, low, high))
            and low <= reference <= high
        ):
            return ToleranceSpec(
                high - reference,
                low - reference,
                limits.group(0),
                "limits",
            )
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
        spec = parse_tolerance_annotation(
            raw_text,
            nominal=getattr(dimension, "measurement", None),
        )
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
