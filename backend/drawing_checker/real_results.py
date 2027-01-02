"""Drop findings that are known to be false. Real problems are still reported."""
import re

# Optional pattern and placement hints, not drawing mistakes.
HINTS = {"HI001", "HI003", "HI016", "HI028", "HI030", "G018", "G021"}


def _angle_gap(a, b):
    gap = abs((a.angle or 0.0) - (b.angle or 0.0)) % 180
    return min(gap, 180 - gap)


def _same_dimension(a, b):
    p, q = a.key_points[1:], b.key_points[1:]
    return (a.dtype == b.dtype and len(p) == len(q) and _angle_gap(a, b) <= 0.5
            and abs((a.measurement or 0) - (b.measurement or 0)) <= 0.01
            and all(abs(s[0] - t[0]) <= 0.01 and abs(s[1] - t[1]) <= 0.01 for s, t in zip(p, q)))


def _covered_by_count(data, finding):
    """True when an "NX" diameter callout covers this hole."""
    for d in data.dims:
        count = re.match(r"\s*(\d+)\s*[xX]", d.text_override or "")
        if d.dtype != "diameter" or not count or d.measurement is None:
            continue
        same = [c for c in data.circles if abs(c.diameter - d.measurement) <= 0.01]
        if len(same) <= int(count[1]) and any(
                tuple(c.center[:2]) == tuple(finding.location[:2]) for c in same):
            return True
    return False


def keep_real_findings(data, findings):
    if data.source != "dxf":
        return findings
    kept = []
    for f in findings:
        if f.code in HINTS:
            continue
        # "<>" in the text means the measured value is still shown.
        if f.code == "G002" and "<>" in f.message:
            continue
        if f.code == "G001" and f.location and _covered_by_count(data, f):
            continue
        if f.code == "G003" and f.location:
            here = [d for d in data.dims if d.pos == f.location]
            if here and not any(o is not d and _same_dimension(d, o) for d in here for o in data.dims):
                continue
        kept.append(f)
    return kept
