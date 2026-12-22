"""Dimension completeness checks for CAD (DXF) drawings.

These checks look for information a manufacturer needs but the drawing does not give:
overall size, arc radii, angled edges, hole quantity and hole position, and chains of dimensions
whose *displayed* values do not add up to the overall dimension.

Every check reports a finding for an engineer to judge. None of them calculates or inserts a value.
"""
import math
import re

from .models import Finding

_NUMBER = re.compile(r"\d*\.?\d+")
# "4X Ø10", "4 x %%c10", "2X DIA 6.5"
_QUANTITY = re.compile(r"(\d+)\s*[xX\u00d7]\s*(?:\u00d8|\u2300|%%c|DIA\.?|\u03c6)\s*(\d*\.?\d+)", re.IGNORECASE)
_GENERAL_RADIUS_NOTE = re.compile(
    r"FILLET|RADII|ALL\s+(?:CORNERS|BENDS|EDGES)|TYP(?:ICAL)?\.?\s*R\s*\d|UNLESS.{0,60}\bR\s?\d", re.IGNORECASE)
_PATTERN_NOTE = re.compile(r"PCD|BOLT\s+CIRCLE|EQ\.?\s*SP|EQUALLY\s+SPACED|BOLT\s+PATTERN|HOLE\s+PATTERN", re.IGNORECASE)


def _tol(cfg, size=0.0):
    """Matching tolerance: the configured value, or 0.05% of the size for large parts."""
    return max(float(cfg.get("match_tolerance", 0.01)), 5e-4 * abs(size))


def displayed_number(dim):
    """The number an engineer reads on a dimension: the typed override if there is one, else the geometry.

    The rendered block text (``display_text``) is deliberately not used: CAD tools differ in how they
    format it (ezdxf writes 100 as "10000"), while an override is text a person typed.
    """
    text = dim.text_override
    if text and text.strip() not in ("", "<>"):
        match = _NUMBER.search(text.replace("<>", ""))
        if match:
            return float(match.group())
    return dim.measurement


def _measured_points(data):
    """Points that linear, aligned and ordinate dimensions measure between."""
    points = []
    for d in data.dims:
        if d.dtype in ("linear", "aligned", "ordinate") and len(d.key_points) >= 3:
            points.extend(d.key_points[1:3])
    return points


def _is_located(point, points, tol):
    """True when both coordinates of ``point`` are fixed by some dimension."""
    x_ok = any(abs(point[0] - p[0]) <= tol for p in points)
    y_ok = any(abs(point[1] - p[1]) <= tol for p in points)
    return x_ok, y_ok


def _outline_layers(cfg):
    return {str(layer).upper() for layer in cfg.get("outline_layers", ["OUTLINE", "0", "VISIBLE"])}


def _cap(findings, limit, code, noun):
    """Keep reports readable: at most ``limit`` findings per check, plus one summary."""
    if len(findings) <= limit:
        return findings
    extra = len(findings) - limit
    summary = Finding("SUGGESTION", code, f"More {noun}", f"{extra} further {noun} were not listed separately.")
    return findings[:limit] + [summary]


# --------------------------------------------------------------------------- D001
def check_overall_size(data, cfg):
    """D001: the outline's overall length or height is not dimensioned."""
    if not data.bbox or not data.dims:
        return []
    x0, y0, x1, y1 = data.bbox
    covering = [d.measurement for d in data.dims
                if d.dtype in ("linear", "aligned", "diameter") and d.measurement is not None]
    covering += [d.measurement * 2 for d in data.dims if d.dtype == "radius" and d.measurement is not None]
    out = []
    for name, size in (("length (X)", x1 - x0), ("height (Y)", y1 - y0)):
        if size <= 1e-6:
            continue
        tol = _tol(cfg, size)
        if not any(abs(value - size) <= tol for value in covering):
            out.append(Finding(
                "WARNING", "D001", "Overall size not dimensioned",
                f"No dimension states the overall {name} of the outline ({size:g}).",
                location=((x0 + x1) / 2, y0 if "X" in name else (y0 + y1) / 2),
                evidence=f"outline extents: {x1 - x0:g} x {y1 - y0:g}",
                suggested_verification="Add an overall dimension, or confirm the size is defined by a "
                                       "chain of dimensions and a reference note."))
    return out


# --------------------------------------------------------------------------- D002
def check_arc_radii(data, cfg):
    """D002: an outline arc has no radius or diameter dimension and no general radius note."""
    arcs = [a for a in data.arcs if a.layer.upper() in _outline_layers(cfg)]
    if not arcs or any(_GENERAL_RADIUS_NOTE.search(t.text) for t in data.texts):
        return []
    radii = [d.measurement for d in data.dims if d.dtype == "radius" and d.measurement is not None]
    diameters = [d.measurement for d in data.dims if d.dtype == "diameter" and d.measurement is not None]
    out, seen = [], set()
    for arc in arcs:
        key = round(arc.radius, 2)
        if key in seen:
            continue
        seen.add(key)
        tol = _tol(cfg, arc.radius)
        if any(abs(r - arc.radius) <= tol for r in radii) or any(abs(d - 2 * arc.radius) <= tol for d in diameters):
            continue
        out.append(Finding(
            "WARNING", "D002", "Arc radius not dimensioned",
            f"An arc of radius {arc.radius:g} has no radius or diameter dimension and no general radius note.",
            location=arc.center, evidence=f"radius={arc.radius:g}",
            suggested_verification="Add a radius dimension or a general note such as 'ALL FILLETS R3'."))
    return _cap(out, 5, "D002", "undimensioned arcs")


# --------------------------------------------------------------------------- D003
def _segments(data, cfg):
    """Straight outline segments from LINE and polyline entities."""
    layers = _outline_layers(cfg)
    for line in data.lines:
        if line.layer.upper() in layers:
            yield line.start, line.end
    for poly in data.polylines:
        if poly.layer.upper() not in layers or len(poly.vertices) < 2:
            continue
        bulges = list(poly.bulges) + [0.0] * len(poly.vertices)
        vertices = list(poly.vertices) + ([poly.vertices[0]] if poly.closed else [])
        for index in range(len(vertices) - 1):
            if abs(bulges[index]) <= 1e-9:               # skip curved segments
                yield vertices[index], vertices[index + 1]


def check_angled_edges(data, cfg):
    """D003: an angled outline edge is neither dimensioned by angle nor located by coordinates."""
    if not data.dims or any(d.dtype == "angular" for d in data.dims):
        return []                  # an angular dimension exists: treat angles as dimensioned
    extent = max((data.bbox[2] - data.bbox[0], data.bbox[3] - data.bbox[1])) if data.bbox else 0.0
    minimum = max(0.01 * extent, float(cfg.get("match_tolerance", 0.01)))
    angle_tolerance = float(cfg.get("angle_tolerance_degrees", 1.0))
    points = _measured_points(data)
    tol = _tol(cfg, extent)
    out, seen = [], set()
    for start, end in _segments(data, cfg):
        length = math.hypot(end[0] - start[0], end[1] - start[1])
        if length < minimum:
            continue
        angle = math.degrees(math.atan2(end[1] - start[1], end[0] - start[0])) % 180
        if min(abs(angle), abs(angle - 90), abs(angle - 180)) <= angle_tolerance:
            continue
        located = all(all(_is_located(p, points, tol)) for p in (start, end))
        aligned = any(
            d.dtype == "aligned" and len(d.key_points) >= 3
            and {tuple(round(c, 2) for c in k) for k in d.key_points[1:3]}
            == {tuple(round(c, 2) for c in start), tuple(round(c, 2) for c in end)}
            for d in data.dims)
        if located or aligned:
            continue
        key = (round(angle, 1), round(length, 1))
        if key in seen:
            continue
        seen.add(key)
        out.append(Finding(
            "SUGGESTION", "D003", "Angled edge not dimensioned",
            f"An edge at {angle:.1f}\u00b0 (length {length:g}) has no angular dimension and its end points "
            "are not located by linear dimensions.",
            location=((start[0] + end[0]) / 2, (start[1] + end[1]) / 2),
            evidence=f"angle={angle:.1f} deg, length={length:g}",
            suggested_verification="Add an angular dimension or dimension both end points of the edge."))
    return _cap(out, 5, "D003", "angled edges")


# --------------------------------------------------------------------------- D004
def check_dimension_chains(data, cfg):
    """D004: displayed chain dimensions do not add up to the displayed overall dimension."""
    tol = float(cfg.get("match_tolerance", 0.01))
    items = []
    for d in data.dims:
        if d.dtype != "linear" or len(d.key_points) < 3 or d.angle is None:
            continue
        value = displayed_number(d)
        if value is None:
            continue
        a, b = d.key_points[1], d.key_points[2]
        horizontal = abs(math.sin(math.radians(d.angle))) < 0.1
        lo, hi = sorted((a[0], b[0]) if horizontal else (a[1], b[1]))
        line_pos = d.key_points[0][1] if horizontal else d.key_points[0][0]
        items.append({"h": horizontal, "lo": lo, "hi": hi, "line": line_pos, "value": value, "dim": d})
    out = []
    for horizontal in (True, False):
        group = [i for i in items if i["h"] == horizontal]
        for chain_line in {round(i["line"], 1) for i in group}:
            chain = sorted((i for i in group if abs(i["line"] - chain_line) <= 0.06), key=lambda i: i["lo"])
            runs, current = [], []
            for item in chain:                               # contiguous runs: end of one = start of next
                if current and abs(item["lo"] - current[-1]["hi"]) <= tol:
                    current.append(item)
                else:
                    if len(current) >= 2:
                        runs.append(current)
                    current = [item]
            if len(current) >= 2:
                runs.append(current)
            for run in runs:
                lo, hi, total = run[0]["lo"], run[-1]["hi"], sum(i["value"] for i in run)
                overall = [i for i in group if i not in run and abs(i["lo"] - lo) <= tol and abs(i["hi"] - hi) <= tol]
                for o in overall:
                    if abs(o["value"] - total) > max(tol, 1e-9):
                        parts = " + ".join(f"{i['value']:g}" for i in run)
                        out.append(Finding(
                            "ERROR", "D004", "Chain dimensions do not add up to the overall dimension",
                            f"The chain {parts} = {total:g}, but the overall dimension over the same span reads "
                            f"{o['value']:g}.",
                            location=o["dim"].pos, evidence=f"chain={total:g}, overall={o['value']:g}",
                            suggested_verification="Check each displayed value against the model geometry."))
    return out


# --------------------------------------------------------------------------- D005
def check_hole_quantities(data, cfg):
    """D005: a '4X Ø10' style callout disagrees with the number of such holes drawn."""
    texts = [t.text for t in data.texts] + [x for d in data.dims for x in (d.text_override, d.display_text) if x]
    seen, out = set(), []
    for text in texts:
        for match in _QUANTITY.finditer(text.replace("<>", "")):
            count, diameter = int(match.group(1)), float(match.group(2))
            if (count, diameter) in seen:
                continue
            seen.add((count, diameter))
            drawn = sum(1 for c in data.circles if abs(c.diameter - diameter) <= _tol(cfg, diameter))
            if drawn == 0 or drawn == count:
                continue         # 0: the hole may be shown only in a section/other view
            severity = "WARNING" if drawn < count else "SUGGESTION"
            out.append(Finding(
                severity, "D005", "Hole quantity callout does not match the drawing",
                f"The callout '{match.group(0).strip()}' states {count} holes, but {drawn} circle(s) of "
                f"\u00d8{diameter:g} are drawn.",
                evidence=f"callout={count}, drawn={drawn}",
                suggested_verification="Check whether the other holes are shown in another view, or correct the "
                                       "callout."))
    return out


# --------------------------------------------------------------------------- D006
def check_hole_positions(data, cfg):
    """D006: a hole centre is not fixed in X and/or Y by any dimension."""
    if not data.circles or not data.dims:
        return []
    if any(_PATTERN_NOTE.search(t.text) for t in data.texts):
        return []                  # patterns (PCD, equally spaced) are located by a note
    points = _measured_points(data)
    tol = _tol(cfg, max(c.radius for c in data.circles))
    out = []
    for circle in data.circles:
        x_ok, y_ok = _is_located(circle.center, points, tol)
        if x_ok and y_ok:
            continue
        axis = "X and Y" if not x_ok and not y_ok else ("X" if not x_ok else "Y")
        out.append(Finding(
            "SUGGESTION", "D006", "Hole position not fully dimensioned",
            f"The centre of the \u00d8{circle.diameter:g} hole at ({circle.center[0]:.1f}, {circle.center[1]:.1f}) "
            f"is not located in {axis} by any dimension.",
            location=circle.center, evidence=f"missing axis: {axis}",
            suggested_verification="Dimension the hole centre from an edge or datum, or add a pattern note."))
    return _cap(out, 10, "D006", "holes with incomplete position")


def run_dimension_checks(data, cfg, category):
    """Run all dimension completeness checks on a DXF drawing."""
    findings = []
    for check in (check_overall_size, check_arc_radii, check_angled_edges, check_dimension_chains,
                  check_hole_quantities, check_hole_positions):
        findings += check(data, cfg)
    return findings
