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
_ANGLE_NOTE = re.compile(
    r"(?<![\d.])(\d+(?:\.\d+)?)\s*(?:\u00b0|DEG(?:REES)?\b)",
    re.IGNORECASE
)


def _check_enabled(cfg, name):
    """Keep legacy configurations enabled unless a check is explicitly disabled."""
    return (cfg.get("phase1_checks") or {}).get(name, True)


def _tol(cfg, size=0.0):
    """Matching tolerance: the configured value, or 0.05% of the size for large parts."""
    return max(float(cfg.get("match_tolerance", 0.01)), 5e-4 * abs(size))


def displayed_number(dim):
    """Return the displayed nominal dimension value."""
    text = dim.text_override

    if text and text.strip() not in ("", "<>"):
        nominal_text = re.sub(
            r"(?:\u00b1|\+/-)\s*\d*\.?\d+|"
            r"[+\-\u2212]\s*\d*\.?\d+"
            r"(?:\s*(?:/\s*|\s+)[+\-\u2212]\s*\d*\.?\d+)?",
            "",
            text.replace("<>", ""),
        )

        match = _NUMBER.search(nominal_text)

        if match:
            return float(match.group())

    return dim.measurement

def _tolerance_bounds(dim):
    """Return explicit dimension bounds; unknown CAD tolerance stays conservative."""
    text = dim.text_override or ""

    symmetric = re.search(
        r"(?:\u00b1|%%p|\+/-)\s*(\d+(?:\.\d*)?|\.\d+)",
        text,
    )

    if symmetric:
        value = float(symmetric.group(1))
        return -value, value, False

    asymmetric = re.search(
        r"\+\s*(\d+(?:\.\d*)?|\.\d+)\s*(?:/\s*)?[-\u2212]\s*"
        r"(\d+(?:\.\d*)?|\.\d+)",
        text,
    )

    if asymmetric:
        return -float(asymmetric.group(2)), float(asymmetric.group(1)), False

    return 0.0, 0.0, bool(dim.has_tolerance)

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


def _axis_span_covered(dims, axis, low, high, tolerance, angle_tolerance):
    """Check whether measured straight-dimension intervals form a full axis chain."""
    intervals = []
    for dimension in dims:
        if dimension.dtype not in ("linear", "aligned") or len(dimension.key_points) < 3:
            continue
        first, second = dimension.key_points[1:3]
        dx, dy = second[0] - first[0], second[1] - first[1]
        angle = math.degrees(math.atan2(dy, dx)) % 180
        difference = min(abs(angle - axis), 180 - abs(angle - axis))
        if difference > angle_tolerance:
            continue
        start, end = (first[0], second[0]) if axis == 0 else (first[1], second[1])
        intervals.append(tuple(sorted((start, end))))

    intervals.sort()
    covered = low
    for start, end in intervals:
        if end < covered - tolerance:
            continue
        if start > covered + tolerance:
            return False
        covered = max(covered, end)
        if covered >= high - tolerance:
            return True
    return False


def _outline_layers(cfg):
    return {str(layer).upper() for layer in cfg.get("outline_layers", ["OUTLINE", "0", "VISIBLE"])}


def _cap(findings, limit, code, noun):
    """Keep reports readable: at most ``limit`` findings per check, plus one summary."""
    if len(findings) <= limit:
        return findings
    extra = len(findings) - limit
    summary = Finding("SUGGESTION", code, f"More {noun}", f"{extra} further {noun} were not listed separately.")
    return findings[:limit] + [summary]


#  D001
def check_overall_size(data, cfg):
    """D001: the outline's overall length or height is not dimensioned."""
    if not data.bbox or not _check_enabled(cfg, "overall_size"):
        return []
    x0, y0, x1, y1 = data.bbox
    covering = [d.measurement for d in data.dims
                if d.dtype in ("linear", "aligned", "diameter") and d.measurement is not None]
    covering += [d.measurement * 2 for d in data.dims if d.dtype == "radius" and d.measurement is not None]
    out = []
    angle_tolerance = float(cfg.get("angle_tolerance_degrees", 1.0))
    for name, size, axis, low, high in (
        ("length (X)", x1 - x0, 0, x0, x1),
        ("height (Y)", y1 - y0, 90, y0, y1),
    ):
        if size <= 1e-6:
            continue
        tol = _tol(cfg, size)
        if (
            not any(abs(value - size) <= tol for value in covering)
            and not _axis_span_covered(data.dims, axis, low, high, tol, angle_tolerance)
        ):
            out.append(Finding(
                "WARNING", "D001", "Overall size not dimensioned",
                f"No dimension states the overall {name} of the outline ({size:g}).",
                location=((x0 + x1) / 2, y0 if "X" in name else (y0 + y1) / 2),
                evidence=f"outline extents: {x1 - x0:g} x {y1 - y0:g}",
                suggested_verification="Add an overall dimension, or confirm the size is defined by a "
                                       "chain of dimensions and a reference note."))
    return out


#  D002
def check_arc_radii(data, cfg):
    """D002: an outline-connected arc may need a radius dimension or general radius note."""
    arcs = [a for a in data.arcs if a.layer.upper() in _outline_layers(cfg)]
    if not arcs or not _check_enabled(cfg, "arc_radius") or any(
        _GENERAL_RADIUS_NOTE.search(t.text) for t in data.texts
    ):
        return []
    tolerance = max(float(cfg.get("match_tolerance", 0.01)), 1e-9)
    segments = list(_segments(data, cfg))

    def endpoint_is_connected(point, start, end):
        dx, dy = end[0] - start[0], end[1] - start[1]
        length_squared = dx * dx + dy * dy
        if length_squared <= 1e-18:
            return math.dist(point, start) <= tolerance
        fraction = max(0.0, min(1.0, (
            (point[0] - start[0]) * dx + (point[1] - start[1]) * dy
        ) / length_squared))
        closest = (start[0] + fraction * dx, start[1] + fraction * dy)
        return math.dist(point, closest) <= tolerance

    radii = [d.measurement for d in data.dims if d.dtype == "radius" and d.measurement is not None]
    diameters = [d.measurement for d in data.dims if d.dtype == "diameter" and d.measurement is not None]
    out, seen = [], set()
    for arc in arcs:
        start_angle = math.radians(arc.start_angle)
        end_angle = math.radians(arc.end_angle)
        endpoints = (
            (arc.center[0] + arc.radius * math.cos(start_angle),
             arc.center[1] + arc.radius * math.sin(start_angle)),
            (arc.center[0] + arc.radius * math.cos(end_angle),
             arc.center[1] + arc.radius * math.sin(end_angle)),
        )
        # A standalone arc can be decorative or belong to another view. Only
        # review arcs that visibly join the configured straight outline.
        if not any(
            endpoint_is_connected(point, start, end)
            for point in endpoints
            for start, end in segments
        ):
            continue
        key = round(arc.radius, 2)
        if key in seen:
            continue
        seen.add(key)
        tol = _tol(cfg, arc.radius)
        if any(abs(r - arc.radius) <= tol for r in radii) or any(abs(d - 2 * arc.radius) <= tol for d in diameters):
            continue
        out.append(Finding(
            "SUGGESTION", "D002", "Arc radius may not be dimensioned",
            f"An arc of radius {arc.radius:g} has no radius or diameter dimension and no general radius note.",
            location=arc.center, evidence=f"radius={arc.radius:g}",
            suggested_verification="Confirm this connected arc is a functional rounded feature, then add a radius dimension or general radius note if required."))
    return _cap(out, 5, "D002", "undimensioned arcs")


#  D003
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
    if not _check_enabled(cfg, "angular_dimension"):
        return []
    extent = max((data.bbox[2] - data.bbox[0], data.bbox[3] - data.bbox[1])) if data.bbox else 0.0
    minimum = max(0.01 * extent, float(cfg.get("match_tolerance", 0.01)))
    angle_tolerance = float(cfg.get("angle_tolerance_degrees", 1.0))
    points = _measured_points(data)
    tol = _tol(cfg, extent)
    out, seen = [], set()

    def has_matching_angular_dimension(start, end, angle):
        for dimension in data.dims:
            if dimension.dtype != "angular":
                continue
            if dimension.measurement is None:
                continue
            measured = abs(float(dimension.measurement)) % 180
            delta = abs(measured - angle) % 180
            delta = min(delta, 180 - delta)
            if delta <= angle_tolerance:
                return True
            if len(dimension.key_points) >= 3:
                vertex = dimension.key_points[0]
                for endpoint in dimension.key_points[1:3]:
                    arm_angle = math.degrees(math.atan2(
                        endpoint[1] - vertex[1], endpoint[0] - vertex[0]
                    )) % 180
                    delta = abs(arm_angle - angle) % 180
                    if min(delta, 180 - delta) <= angle_tolerance:
                        return True
        midpoint = ((start[0] + end[0]) / 2, (start[1] + end[1]) / 2)
        for text in data.texts:
            for match in _ANGLE_NOTE.finditer(text.text):
                annotated = float(match.group(1)) % 180
                delta = abs(annotated - angle) % 180
                if min(delta, 180 - delta) > angle_tolerance:
                    continue
                if math.hypot(text.pos[0] - midpoint[0], text.pos[1] - midpoint[1]) <= max(
                    2 * minimum, 0.1 * extent
                ):
                    return True
        return False

    for start, end in _segments(data, cfg):
        length = math.hypot(end[0] - start[0], end[1] - start[1])
        if length < minimum:
            continue
        angle = math.degrees(math.atan2(end[1] - start[1], end[0] - start[0])) % 180
        if min(abs(angle), abs(angle - 90), abs(angle - 180)) <= angle_tolerance:
            continue
        if has_matching_angular_dimension(start, end, angle):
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


#  D004
def check_dimension_chains(data, cfg):
    """D004: displayed chain dimensions do not add up to the displayed overall dimension."""
    if not _check_enabled(cfg, "dimension_chain"):
        return []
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
        lower_tolerance, upper_tolerance, unknown_tolerance = _tolerance_bounds(d)
        items.append({
            "h": horizontal, "lo": lo, "hi": hi, "line": line_pos,
            "value": value, "dim": d,
            "lower_tolerance": lower_tolerance,
            "upper_tolerance": upper_tolerance,
            "unknown_tolerance": unknown_tolerance,
        })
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
                lo, hi = run[0]["lo"], run[-1]["hi"]
                total = sum(i["value"] for i in run)
                overall = [i for i in group if i not in run and abs(i["lo"] - lo) <= tol and abs(i["hi"] - hi) <= tol]
                for o in overall:
                    chain_low = total + sum(i["lower_tolerance"] for i in run)
                    chain_high = total + sum(i["upper_tolerance"] for i in run)
                    overall_low = o["value"] + o["lower_tolerance"]
                    overall_high = o["value"] + o["upper_tolerance"]
                    uncertain_tolerance = any(i["unknown_tolerance"] for i in run + [o])
                    inconsistent = (
                        chain_high < overall_low - tol or overall_high < chain_low - tol
                    )
                    nominal_difference = abs(total - o["value"])
                    if inconsistent and not uncertain_tolerance:
                        parts = " + ".join(f"{i['value']:g}" for i in run)
                        out.append(Finding(
                            "ERROR", "D004", "Chain dimensions do not add up to the overall dimension",
                            f"The chain {parts} = {total:g}, but the overall dimension over the same span reads "
                            f"{o['value']:g}.",
                            location=o["dim"].pos, evidence=f"chain={total:g}, overall={o['value']:g}",
                            suggested_verification="Check each displayed value against the model geometry."))
                    elif uncertain_tolerance and nominal_difference > tol:
                        parts = " + ".join(f"{i['value']:g}" for i in run)
                        out.append(Finding(
                            "SUGGESTION", "D004", "Dimension chain needs tolerance review",
                            f"The chain {parts} = {total:g}, while the overall value reads "
                            f"{o['value']:g}; at least one CAD tolerance is present but its "
                            "limits could not be read, so consistency cannot be confirmed.",
                            location=o["dim"].pos,
                            evidence=(f"chain={total:g}; overall={o['value']:g}; "
                                      "tolerance_limits=unavailable"),
                            suggested_verification=(
                                "Inspect the native dimension styles and compare their full tolerance intervals."
                            ),
                        ))
    return out


#  D005
def check_hole_quantities(data, cfg):
    """D005: compare model-space hole callouts with extracted model-space circles.

    Paper-space callouts are excluded because their coordinates and view
    relationships cannot currently be mapped reliably to model-space geometry.
    """
    if not _check_enabled(cfg, "hole_quantity"):
        return []

    texts = [
        t.text for t in data.texts
        if getattr(t, "space", "model") == "model"
    ]

    texts += [
        value
        for d in data.dims
        for value in (d.text_override, d.display_text)
        if value
    ]

    seen = set()
    out = []

    for text in texts:
        for match in _QUANTITY.finditer(text.replace("<>", "")):
            count = int(match.group(1))
            diameter = float(match.group(2))

            key = (count, diameter)
            if key in seen:
                continue
            seen.add(key)

            drawn = sum(
                1 for circle in data.circles
                if abs(circle.diameter - diameter) <= _tol(cfg, diameter)
            )

            # No matching circles may mean another view or an unextracted feature.
            if drawn == 0 or drawn == count:
                continue

            severity = "WARNING" if drawn < count else "SUGGESTION"

            out.append(Finding(
                severity,
                "D005",
                "Hole quantity callout does not match the drawing",
                f"The callout '{match.group(0).strip()}' states {count} holes, "
                f"but {drawn} matching model-space circle(s) are drawn.",
                evidence=f"callout={count}, drawn={drawn}",
                suggested_verification=(
                    "Check other drawing views and confirm whether all holes "
                    "are represented by extracted model-space circles."
                ),
            ))

    return out

# D006
def check_hole_positions(data, cfg):
    """D006: conservatively check whether hole centres have X and Y location dimensions.

    Only horizontal/vertical linear dimensions with an endpoint matching
    the hole centre are accepted as location evidence.

    Pattern notes are not treated as automatic proof because their scope
    and relationship to individual holes cannot currently be established.
    """
    if not data.circles or not _check_enabled(cfg, "hole_position"):
        return []

    tol = _tol(cfg, max(c.radius for c in data.circles))
    out = []

    for circle in data.circles:
        x_ok = False
        y_ok = False

        for dim in data.dims:
            if dim.dtype != "linear" or len(dim.key_points) < 3:
                continue

            if dim.angle is None:
                continue

            angle = float(dim.angle) % 180.0
            endpoints = dim.key_points[1:3]

            # A dimension endpoint must coincide with the hole centre,
            # not merely share one coordinate with an unrelated feature.
            endpoint_matches = any(
                abs(circle.center[0] - point[0]) <= tol
                and abs(circle.center[1] - point[1]) <= tol
                for point in endpoints
            )

            if not endpoint_matches:
                continue

            if min(angle, 180.0 - angle) <= 1.0:
                x_ok = True
            elif abs(angle - 90.0) <= 1.0:
                y_ok = True

            if x_ok and y_ok:
                break

        if x_ok and y_ok:
            continue

        axis = (
            "X and Y" if not x_ok and not y_ok
            else ("X" if not x_ok else "Y")
        )

        out.append(Finding(
            "SUGGESTION",
            "D006",
            "Hole position needs dimension verification",
            (
                f"The centre of the \u00d8{circle.diameter:g} hole at "
                f"({circle.center[0]:.1f}, {circle.center[1]:.1f}) "
                f"has no matching {axis} location dimension detected."
            ),
            location=circle.center,
            evidence=f"missing axis: {axis}",
            suggested_verification=(
                "Verify the hole centre dimensions from the intended datum. "
                "If a PCD or equally-spaced pattern note defines its position, "
                "confirm that the note applies to this hole pattern."
            ),
        ))

    return _cap(out, 10, "D006", "holes with incomplete position")


def run_dimension_checks(data, cfg, category):
    """Run all dimension completeness checks on a DXF drawing."""
    findings = []
    for check in (check_overall_size, check_arc_radii, check_angled_edges, check_dimension_chains,
                  check_hole_quantities, check_hole_positions):
        findings += check(data, cfg)
    return findings
