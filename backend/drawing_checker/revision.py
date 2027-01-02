"""Find what changed between two revisions of a drawing.

``revision_features`` reduces a drawing to comparable facts (title block, size, displayed dimension values,
hole positions and sizes, notes). ``compare_revisions`` reports differences as findings:

    REV001 title block field changed / revision label not updated
    REV002 dimension changed, added or removed
    REV003 hole added, removed, moved or resized
    REV004 note added or removed
    REV005 overall size changed

Dimensions are compared by their displayed value, as an engineer reads them. A change is information for
review, not an error: revisions are supposed to change things.
"""
import math
import re
from collections import Counter

from .dimension_checks import displayed_number
from .extractor import extract
from .models import Finding

_TITLE_LINE = re.compile(r"^(?:DRG|DWG|DRAWING|PART)\b.*|^REV(?:ISION)?\b.*|^SCALE\b.*|^UNITS?\b.*|^MATERIAL\b.*|^MATL\b.*",
                         re.IGNORECASE)
_TRACKED_FIELDS = ("material", "drawing_no", "scale", "units")


def _notes(data):
    """Normalised free-text notes (title block lines and bare numbers excluded)."""
    dimension_texts = {x.strip().upper() for d in data.dims for x in (d.text_override, d.display_text) if x}
    notes = set()
    for text in data.texts:
        for line in text.text.splitlines():
            line = " ".join(line.upper().split())
            if len(line) >= 4 and re.search(r"[A-Z]{2}", line) and not _TITLE_LINE.match(line) \
                    and line not in dimension_texts:
                notes.add(line)
    return sorted(notes)


def revision_features(data):
    """Comparable, JSON-serialisable facts about a DXF drawing."""
    size = None
    if data.bbox:
        size = [round(data.bbox[2] - data.bbox[0], 3), round(data.bbox[3] - data.bbox[1], 3)]

    dimensions = []
    for d in data.dims:
        value = displayed_number(d)
        if value is not None:
            dimensions.append({"type": d.dtype, "value": round(float(value), 3)})

    lines = []
    for line in data.lines:
        start = [round(float(v), 3) for v in line.start]
        end = [round(float(v), 3) for v in line.end]

        # Canonical endpoint order: reversed endpoints become identical.
        if tuple(start) > tuple(end):
            start, end = end, start

        lines.append({
            "start": start,
            "end": end,
            "layer": (line.layer or "").strip().upper(),
        })

    lines.sort(key=lambda item: (
        item["layer"], item["start"], item["end"]
    ))

    arcs = []

    for arc in data.arcs:
        arcs.append({
            "center": [
                round(float(arc.center[0]), 3),
                round(float(arc.center[1]), 3),
            ],
            "radius": round(float(arc.radius), 3),
            "start_angle": round(float(arc.start_angle) % 360.0, 4),
            "end_angle": round(float(arc.end_angle) % 360.0, 4),
            "layer": (arc.layer or "").strip().upper(),
        })

    arcs.sort(key=lambda a: (
        a["layer"],
        a["center"],
        a["radius"],
        a["start_angle"],
        a["end_angle"],
    ))

    polylines = []

    for polyline in data.polylines:
        vertices = [
            [round(float(x), 3), round(float(y), 3)]
            for x, y in polyline.vertices
        ]

        bulges = [
            round(float(b), 6)
            for b in polyline.bulges
        ]

        # Missing bulges are treated as straight segments.
        bulges = (bulges + [0.0] * len(vertices))[:len(vertices)]

        polylines.append({
            "vertices": vertices,
            "closed": bool(polyline.closed),
            "bulges": bulges,
            "layer": (polyline.layer or "").strip().upper(),
        })

    polylines.sort(key=lambda p: (
        p["layer"],
        p["closed"],
        len(p["vertices"]),
        p["vertices"],
    ))

    splines = []

    for spline in data.splines:
        control_points = [
            [round(float(x), 3), round(float(y), 3)]
            for x, y in spline.control_points
        ]

        fit_points = [
            [round(float(x), 3), round(float(y), 3)]
            for x, y in spline.fit_points
        ]

        splines.append({
            "control_points": control_points,
            "fit_points": fit_points,
            "degree": int(spline.degree),
            "knots": [
                round(float(value), 6)
                for value in spline.knots
            ],
            "weights": [
                round(float(value), 6)
                for value in spline.weights
            ],
            "layer": (spline.layer or "").strip().upper(),
        })

    splines.sort(key=lambda s: (
        s["layer"],
        s["degree"],
        s["control_points"],
        s["fit_points"],
        s["knots"],
        s["weights"],
    ))

    return {
        "title_block": {k: (data.title_block.get(k) or "").strip() for k in
                        ("material", "drawing_no", "revision", "scale", "units")},
        "size": size,
        "dimensions": sorted(dimensions, key=lambda x: (x["type"], x["value"])),
        "holes": sorted(({"x": round(c.center[0], 3), "y": round(c.center[1], 3), "d": round(c.diameter, 3)}
                         for c in data.circles), key=lambda h: (h["x"], h["y"])),
        "lines": lines,
        "arcs": arcs,
        "polylines": polylines,
        "splines": splines,
        "notes": _notes(data),
    }


def features_from_path(path, cfg):
    """Extract a DXF file and return its comparable features."""
    return revision_features(extract(path, cfg["outline_layers"]))


def _diff_dimensions(old, new):
    out = []
    for dtype in sorted({d["type"] for d in old} | {d["type"] for d in new}):
        before = Counter(d["value"] for d in old if d["type"] == dtype)
        after = Counter(d["value"] for d in new if d["type"] == dtype)
        removed, added = sorted((before - after).elements()), sorted((after - before).elements())

        if len(removed) == len(added):
            out += [("changed", dtype, a, b) for a, b in zip(removed, added)]
        else:
            out += [("removed", dtype, a, None) for a in removed] + [("added", dtype, None, b) for b in added]

    return out


def _distance(a, b):
    return math.hypot(a["x"] - b["x"], a["y"] - b["y"])


def _diff_holes(old, new, tolerance, far):
    """Match holes by position (``tolerance``), then unmatched equal-sized holes up to ``far`` away.

    Returns (moved, resized, removed, added). A hole that only moved is not reported as removed + added.
    """
    remaining, moved, resized, unmatched = list(new), [], [], []

    for hole in old:
        nearest = min(remaining, key=lambda n: _distance(n, hole), default=None)

        if nearest is None or _distance(nearest, hole) > tolerance:
            unmatched.append(hole)
            continue

        remaining.remove(nearest)

        if _distance(nearest, hole) > 0.05:
            moved.append((hole, nearest))

        if abs(nearest["d"] - hole["d"]) > 1e-3:
            resized.append((hole, nearest))

    removed = []

    for hole in unmatched:
        candidates = [n for n in remaining if abs(n["d"] - hole["d"]) <= 1e-3 and _distance(n, hole) <= far]

        if candidates:
            nearest = min(candidates, key=lambda n: _distance(n, hole))
            remaining.remove(nearest)
            moved.append((hole, nearest))
        else:
            removed.append(hole)

    return moved, resized, removed, remaining


def _line_length(line):
    return math.hypot(
        line["end"][0] - line["start"][0],
        line["end"][1] - line["start"][1],
    )


def _line_midpoint(line):
    return (
        (line["start"][0] + line["end"][0]) / 2,
        (line["start"][1] + line["end"][1]) / 2,
    )


def _line_distance(a, b):
    """Endpoint distance, independent of endpoint direction."""
    direct = (
        math.dist(a["start"], b["start"])
        + math.dist(a["end"], b["end"])
    )

    reverse = (
        math.dist(a["start"], b["end"])
        + math.dist(a["end"], b["start"])
    )

    return min(direct, reverse)


def _diff_lines(old, new, tolerance=0.01, far=25.0):
    """Return moved, length-changed, removed and added lines.

    Lines are matched only within the same layer.
    Endpoint direction does not affect matching.
    """
    remaining = list(enumerate(new))
    matched = []
    unmatched_old = []

    for old_index, before in enumerate(old):
        candidates = []

        for new_index, after in remaining:
            if before.get("layer", "") != after.get("layer", ""):
                continue

            midpoint_a = _line_midpoint(before)
            midpoint_b = _line_midpoint(after)

            midpoint_distance = math.dist(midpoint_a, midpoint_b)

            if midpoint_distance > far:
                continue

            length_delta = abs(
                _line_length(before) - _line_length(after)
            )

            endpoint_distance = _line_distance(before, after)

            candidates.append((
                midpoint_distance + length_delta,
                new_index,
                after,
                endpoint_distance,
                length_delta,
            ))

        if not candidates:
            unmatched_old.append(before)
            continue

        candidates.sort(key=lambda item: (item[0], item[1]))

        _, chosen_index, after, endpoint_distance, length_delta = candidates[0]

        remaining = [
            item for item in remaining if item[0] != chosen_index
        ]

        matched.append((before, after, endpoint_distance, length_delta))

    moved = []
    length_changed = []

    for before, after, endpoint_distance, length_delta in matched:
        if length_delta > tolerance:
            length_changed.append((before, after))

        if endpoint_distance > tolerance * 2:
            moved.append((before, after))

    removed = unmatched_old
    added = [line for _, line in remaining]

    return moved, length_changed, removed, added

def _polyline_variants(polyline):
    """Generate equivalent forward/reverse and cyclic representations."""
    vertices = [tuple(p) for p in polyline["vertices"]]
    bulges = list(polyline.get("bulges", []))
    count = len(vertices)

    bulges = (bulges + [0.0] * count)[:count]

    if not count:
        return []

    variants = []

    def add_variant(v, b):
        variants.append((v, b))

    # Forward representation.
    if polyline["closed"]:
        for offset in range(count):
            add_variant(
                vertices[offset:] + vertices[:offset],
                bulges[offset:] + bulges[:offset],
            )
    else:
        add_variant(vertices, bulges)

    # Reverse direction.
    reversed_vertices = list(reversed(vertices))

    reversed_bulges = [0.0] * count

    if polyline["closed"]:
        for i in range(count):
            old_index = count - 1 - i
            previous_index = (old_index - 1) % count
            reversed_bulges[i] = -bulges[previous_index]

        for offset in range(count):
            add_variant(
                reversed_vertices[offset:] + reversed_vertices[:offset],
                reversed_bulges[offset:] + reversed_bulges[:offset],
            )
    else:
        for i in range(count - 1):
            reversed_bulges[i] = -bulges[count - 2 - i]

        add_variant(reversed_vertices, reversed_bulges)

    return variants


def _align_polylines(first, second):
    """Find the closest equivalent vertex ordering."""
    if len(first["vertices"]) != len(second["vertices"]):
        return None

    first_variants = _polyline_variants(first)
    second_variants = _polyline_variants(second)

    best = None

    for a_vertices, a_bulges in first_variants:
        for b_vertices, b_bulges in second_variants:
            distances = [
                math.dist(a, b)
                for a, b in zip(a_vertices, b_vertices)
            ]

            score = (
                max(distances, default=0.0),
                sum(distances),
            )

            if best is None or score < best[0]:
                best = (
                    score,
                    a_vertices,
                    a_bulges,
                    b_vertices,
                    b_bulges,
                )

    return best

def _diff_polylines(old, new, tolerance=0.01, far=25.0):
    """Match polylines and return changed pairs, removed and added."""
    candidates = []

    for old_index, before in enumerate(old):
        for new_index, after in enumerate(new):
            aligned = _align_polylines(before, after)

            if aligned is None:
                continue

            score = aligned[0]

            if score[0] > far:
                continue

            candidates.append((
                score,
                old_index,
                new_index,
                aligned,
            ))

    candidates.sort(key=lambda item: (
        item[0],
        item[1],
        item[2],
    ))

    used_old = set()
    used_new = set()
    changed = []

    for _, old_index, new_index, aligned in candidates:
        if old_index in used_old or new_index in used_new:
            continue

        used_old.add(old_index)
        used_new.add(new_index)

        changed.append((
            old[old_index],
            new[new_index],
            aligned,
        ))

    removed = [
        p for i, p in enumerate(old)
        if i not in used_old
    ]

    added = [
        p for i, p in enumerate(new)
        if i not in used_new
    ]

    return changed, removed, added

def _angle_distance(a, b):
    """Smallest angular difference in degrees."""
    return abs((float(a) - float(b) + 180.0) % 360.0 - 180.0)


def _arc_match_score(before, after):
    """Return geometric matching score for two arcs."""
    center_distance = math.dist(
        before["center"], after["center"]
    )
    radius_difference = abs(
        before["radius"] - after["radius"]
    )

    return center_distance + radius_difference


def _diff_arcs(old, new, tolerance=0.01, far=25.0):
    """Match arcs and return changed pairs, removed and added."""
    candidates = []

    for old_index, before in enumerate(old):
        for new_index, after in enumerate(new):
            score = _arc_match_score(before, after)

            if score > far:
                continue

            candidates.append((
                score, old_index, new_index
            ))

    candidates.sort()

    used_old = set()
    used_new = set()
    changed = []

    for score, old_index, new_index in candidates:
        if old_index in used_old or new_index in used_new:
            continue

        used_old.add(old_index)
        used_new.add(new_index)

        changed.append((
            old[old_index],
            new[new_index],
        ))

    removed = [
        arc for i, arc in enumerate(old)
        if i not in used_old
    ]

    added = [
        arc for i, arc in enumerate(new)
        if i not in used_new
    ]

    return changed, removed, added

def _spline_match_score(before, after):
    """Compare spline signatures without assuming curve equivalence."""
    if before["degree"] != after["degree"]:
        return None

    if bool(before["control_points"]) != bool(after["control_points"]):
        return None

    if bool(before["fit_points"]) != bool(after["fit_points"]):
        return None

    old_points = before["control_points"] or before["fit_points"]
    new_points = after["control_points"] or after["fit_points"]

    if len(old_points) != len(new_points):
        return None

    if not old_points:
        return None

    return sum(
        math.dist(a, b)
        for a, b in zip(old_points, new_points)
    ) / len(old_points)


def _diff_splines(old, new, far=25.0):
    """Match comparable splines; unmatched parameterizations stay separate."""
    candidates = []

    for old_index, before in enumerate(old):
        for new_index, after in enumerate(new):
            score = _spline_match_score(before, after)

            if score is None or score > far:
                continue

            candidates.append((score, old_index, new_index))

    candidates.sort()

    used_old = set()
    used_new = set()
    changed = []

    for score, old_index, new_index in candidates:
        if old_index in used_old or new_index in used_new:
            continue

        used_old.add(old_index)
        used_new.add(new_index)

        changed.append((old[old_index], new[new_index]))

    removed = [
        spline for i, spline in enumerate(old)
        if i not in used_old
    ]

    added = [
        spline for i, spline in enumerate(new)
        if i not in used_new
    ]

    return changed, removed, added

def compare_revisions(old, new, cfg=None):
    """Compare two feature dicts (old revision first) and return findings."""
    out = []

    old_tb, new_tb = old["title_block"], new["title_block"]
    old_drawing_no = (old_tb.get("drawing_no") or "").strip()
    new_drawing_no = (new_tb.get("drawing_no") or "").strip()

    if old_drawing_no and new_drawing_no and old_drawing_no != new_drawing_no:
        out.append(Finding(
            "WARNING",
            "REV011",
            "Drawing identity mismatch",
            f"Comparing different drawing numbers: "
            f"'{old_drawing_no}' and '{new_drawing_no}'. "
            "Confirm these are intended to be compared before reviewing revision changes.",
            evidence=f"{old_drawing_no} -> {new_drawing_no}",
            suggested_verification="Verify both files belong to the same drawing identity."
        ))

    for field in _TRACKED_FIELDS:
        if field == "drawing_no":
            continue

        if old_tb.get(field) != new_tb.get(field):
            out.append(Finding(
                "WARNING",
                "REV001",
                f"{field.replace('_', ' ').title()} changed",
                f"{field.replace('_', ' ')} changed from '{old_tb.get(field) or 'empty'}' to "
                f"'{new_tb.get(field) or 'empty'}'.",
                evidence=f"{old_tb.get(field)!r} -> {new_tb.get(field)!r}"
            ))

    if old["size"] != new["size"] and old["size"] and new["size"]:
        out.append(Finding(
            "WARNING",
            "REV005",
            "Overall size changed",
            f"The outline changed from {old['size'][0]:g} x {old['size'][1]:g} to "
            f"{new['size'][0]:g} x {new['size'][1]:g}.",
            evidence=f"{old['size']} -> {new['size']}"
        ))

    for kind, dtype, before, after in _diff_dimensions(
        old["dimensions"], new["dimensions"]
    ):
        if kind == "changed":
            message = f"A {dtype} dimension changed from {before:g} to {after:g}."
            evidence = f"{before:g} -> {after:g}"

        elif kind == "removed":
            message = f"A {dtype} dimension of {before:g} was removed."
            evidence = f"{before:g} removed"

        else:
            message = f"A {dtype} dimension of {after:g} was added."
            evidence = f"{after:g} added"

        out.append(Finding(
            "WARNING" if kind == "changed" else "SUGGESTION",
            "REV002",
            f"Dimension {kind}",
            message,
            evidence=evidence
        ))

    # Line comparison
    line_tolerance = float(
        (cfg or {}).get("revision_line_tolerance", 0.01)
    )

    line_far = max(
        1.0,
        0.25 * max(new.get("size") or old.get("size") or [0, 0])
    )

    moved_lines, changed_lengths, removed_lines, added_lines = _diff_lines(
        old.get("lines", []),
        new.get("lines", []),
        tolerance=line_tolerance,
        far=line_far,
    )

    for before, after in moved_lines:
        out.append(Finding(
            "WARNING",
            "REV007",
            "Line moved",
            f"A line on layer '{after['layer']}' changed position.",
            evidence=f"{before['start']} -> {before['end']} changed to "
                    f"{after['start']} -> {after['end']}",
            location=tuple(after["start"]),
        ))

    for before, after in changed_lengths:
        out.append(Finding(
            "WARNING",
            "REV007",
            "Line length changed",
            f"A line on layer '{after['layer']}' changed length from "
            f"{_line_length(before):g} to {_line_length(after):g}.",
            evidence=f"{_line_length(before):g} -> {_line_length(after):g}",
            location=tuple(after["start"]),
        ))

    for line in removed_lines:
        out.append(Finding(
            "WARNING",
            "REV007",
            "Line removed",
            f"A line on layer '{line['layer']}' from "
            f"{line['start']} to {line['end']} is no longer present.",
        ))

    for line in added_lines:
        out.append(Finding(
            "WARNING",
            "REV007",
            "Line added",
            f"A new line on layer '{line['layer']}' appears from "
            f"{line['start']} to {line['end']}.",
            location=tuple(line["start"]),
        ))

    # Polyline comparison
    poly_tolerance = float(
        (cfg or {}).get("revision_polyline_tolerance", 0.01)
    )

    poly_far = max(
        1.0,
        0.25 * max(new.get("size") or old.get("size") or [0, 0])
    )

    changed_polylines, removed_polylines, added_polylines = (
        _diff_polylines(
            old.get("polylines", []),
            new.get("polylines", []),
            tolerance=poly_tolerance,
            far=poly_far,
        )
    )

    for before, after, aligned in changed_polylines:
        _, old_vertices, old_bulges, new_vertices, new_bulges = aligned

        if before["closed"] != after["closed"]:
            out.append(Finding(
                "WARNING",
                "REV008",
                "Polyline closed state changed",
                f"A polyline changed from "
                f"{'closed' if before['closed'] else 'open'} to "
                f"{'closed' if after['closed'] else 'open'}.",
                location=tuple(after["vertices"][0]) if after["vertices"] else None,
            ))

        if before["layer"] != after["layer"]:
            out.append(Finding(
                "WARNING",
                "REV008",
                "Polyline layer changed",
                f"A polyline moved from layer '{before['layer']}' "
                f"to '{after['layer']}'.",
                location=tuple(after["vertices"][0]) if after["vertices"] else None,
            ))

        vertex_delta = max(
            (
                math.dist(a, b)
                for a, b in zip(old_vertices, new_vertices)
            ),
            default=0.0,
        )

        if vertex_delta > poly_tolerance:
            out.append(Finding(
                "WARNING",
                "REV008",
                "Polyline vertices changed",
                f"A polyline vertex position changed. "
                f"Maximum corresponding vertex deviation: "
                f"{vertex_delta:g}.",
                location=tuple(after["vertices"][0]) if after["vertices"] else None,
            ))

        bulge_delta = max(
            (
                abs(a - b)
                for a, b in zip(old_bulges, new_bulges)
            ),
            default=0.0,
        )

        if bulge_delta > 1e-6:
            out.append(Finding(
                "WARNING",
                "REV008",
                "Polyline curve changed",
                f"A polyline's bulge geometry changed. "
                f"Maximum bulge difference: {bulge_delta:g}.",
                location=tuple(after["vertices"][0]) if after["vertices"] else None,
            ))

    for polyline in removed_polylines:
        out.append(Finding(
            "WARNING",
            "REV008",
            "Polyline removed",
            f"A polyline with {len(polyline['vertices'])} vertices "
            f"on layer '{polyline['layer']}' was removed.",
        ))

    for polyline in added_polylines:
        out.append(Finding(
            "WARNING",
            "REV008",
            "Polyline added",
            f"A polyline with {len(polyline['vertices'])} vertices "
            f"was added on layer '{polyline['layer']}'.",
            location=tuple(polyline["vertices"][0]) if polyline["vertices"] else None,
        ))

    # Hole comparison
    extent = max(new["size"] or old["size"] or [0, 0])

    moved, resized, removed, added = _diff_holes(
        old["holes"],
        new["holes"],
        max(1.0, 0.02 * extent),
        0.25 * extent
    )

    for before, after in moved:
        out.append(Finding(
            "WARNING",
            "REV003",
            "Hole moved",
            f"A Ø{after['d']:g} hole moved from "
            f"({before['x']:g}, {before['y']:g}) to "
            f"({after['x']:g}, {after['y']:g}).",
            location=(after["x"], after["y"])
        ))

    for before, after in resized:
        out.append(Finding(
            "WARNING",
            "REV003",
            "Hole diameter changed",
            f"The hole at ({after['x']:g}, {after['y']:g}) changed "
            f"from Ø{before['d']:g} to Ø{after['d']:g}.",
            location=(after["x"], after["y"])
        ))

    for hole in removed:
        out.append(Finding(
            "WARNING",
            "REV003",
            "Hole removed",
            f"The Ø{hole['d']:g} hole at "
            f"({hole['x']:g}, {hole['y']:g}) is no longer present."
        ))

    for hole in added:
        out.append(Finding(
            "WARNING",
            "REV003",
            "Hole added",
            f"A new Ø{hole['d']:g} hole appears at "
            f"({hole['x']:g}, {hole['y']:g}).",
            location=(hole["x"], hole["y"])
        ))

    # Notes comparison
    for note in sorted(set(old["notes"]) - set(new["notes"]))[:10]:
        out.append(Finding(
            "SUGGESTION",
            "REV004",
            "Note removed",
            f"The note '{note}' is no longer present."
        ))

    for note in sorted(set(new["notes"]) - set(old["notes"]))[:10]:
        out.append(Finding(
            "SUGGESTION",
            "REV004",
            "Note added",
            f"A new note appears: '{note}'."
        ))

    # Revision label comparison
    if out and old_tb.get("revision") == new_tb.get("revision"):
        out.insert(0, Finding(
            "WARNING",
            "REV001",
            "Revision label not updated",
            f"The drawing changed, but the revision is still "
            f"'{new_tb.get('revision') or 'empty'}'."
        ))

    elif old_tb.get("revision") != new_tb.get("revision"):
        out.append(Finding(
            "SUGGESTION",
            "REV001",
            "Revision label updated",
            f"Revision changed from "
            f"'{old_tb.get('revision') or 'empty'}' to "
            f"'{new_tb.get('revision') or 'empty'}'."
        ))

    # REV009: Arc comparison
    arc_tolerance = float(
        (cfg or {}).get("revision_arc_tolerance", 0.01)
    )

    extent = max(new.get("size") or old.get("size") or [1, 1])
    arc_far = max(1.0, 0.25 * extent)

    changed_arcs, removed_arcs, added_arcs = _diff_arcs(
        old.get("arcs", []),
        new.get("arcs", []),
        tolerance=arc_tolerance,
        far=arc_far,
    )

    for before, after in changed_arcs:
        center_delta = math.dist(
            before["center"], after["center"]
        )
        radius_delta = abs(
            before["radius"] - after["radius"]
        )

        if center_delta > arc_tolerance:
            out.append(Finding(
                "WARNING",
                "REV009",
                "Arc center moved",
                f"Arc center changed by {center_delta:g} drawing units.",
                location=tuple(after["center"]),
            ))

        if radius_delta > arc_tolerance:
            out.append(Finding(
                "WARNING",
                "REV009",
                "Arc radius changed",
                f"Arc radius changed from {before['radius']:g} "
                f"to {after['radius']:g}.",
                location=tuple(after["center"]),
            ))

        start_delta = _angle_distance(
            before["start_angle"], after["start_angle"]
        )
        end_delta = _angle_distance(
            before["end_angle"], after["end_angle"]
        )

        if start_delta > 0.01 or end_delta > 0.01:
            out.append(Finding(
                "WARNING",
                "REV009",
                "Arc angle changed",
                f"Arc angular boundaries changed. "
                f"Start difference: {start_delta:g} degrees; "
                f"end difference: {end_delta:g} degrees.",
                location=tuple(after["center"]),
            ))

        if before["layer"] != after["layer"]:
            out.append(Finding(
                "WARNING",
                "REV009",
                "Arc layer changed",
                f"Arc moved from layer '{before['layer']}' "
                f"to '{after['layer']}'.",
                location=tuple(after["center"]),
            ))

    for arc in removed_arcs:
        out.append(Finding(
            "WARNING",
            "REV009",
            "Arc removed",
            f"An arc with radius {arc['radius']:g} "
            f"on layer '{arc['layer']}' was removed.",
        ))

    for arc in added_arcs:
        out.append(Finding(
            "WARNING",
            "REV009",
            "Arc added",
            f"An arc with radius {arc['radius']:g} "
            f"on layer '{arc['layer']}' was added.",
            location=tuple(arc["center"]),
        ))

    # REV010: Spline comparison
    spline_far = float(
        (cfg or {}).get(
            "revision_spline_far",
            max(25.0, 0.25 * extent)
        )
    )

    changed_splines, removed_splines, added_splines = _diff_splines(
        old.get("splines", []),
        new.get("splines", []),
        far=spline_far,
    )

    for before, after in changed_splines:
        old_points = before["control_points"] or before["fit_points"]
        new_points = after["control_points"] or after["fit_points"]

        point_delta = max(
            (
                math.dist(a, b)
                for a, b in zip(old_points, new_points)
            ),
            default=0.0,
        )

        if point_delta > 0.01:
            out.append(Finding(
                "WARNING",
                "REV010",
                "Spline geometry changed",
                f"Spline defining points changed. "
                f"Maximum corresponding point deviation: "
                f"{point_delta:g} drawing units.",
            ))

        if before["knots"] != after["knots"]:
            out.append(Finding(
                "WARNING",
                "REV010",
                "Spline knot data changed",
                "Spline knot values changed between revisions.",
            ))

        if before["weights"] != after["weights"]:
            out.append(Finding(
                "WARNING",
                "REV010",
                "Spline weights changed",
                "Spline control-point weights changed between revisions.",
            ))

        if before["layer"] != after["layer"]:
            out.append(Finding(
                "WARNING",
                "REV010",
                "Spline layer changed",
                f"Spline moved from layer '{before['layer']}' "
                f"to '{after['layer']}'.",
            ))

    for spline in removed_splines:
        point_count = len(
            spline["control_points"] or spline["fit_points"]
        )
        out.append(Finding(
            "WARNING",
            "REV010",
            "Spline removed",
            f"A degree {spline['degree']} spline with "
            f"{point_count} defining points on layer "
            f"'{spline['layer']}' was removed.",
        ))

    for spline in added_splines:
        point_count = len(
            spline["control_points"] or spline["fit_points"]
        )
        out.append(Finding(
            "WARNING",
            "REV010",
            "Spline added",
            f"A degree {spline['degree']} spline with "
            f"{point_count} defining points on layer "
            f"'{spline['layer']}' was added.",
        ))

    # No differences check
    if not out:
        out.append(Finding(
            "SUGGESTION",
            "REV006",
            "No differences found",
            "None of the compared features (title block, size, dimensions, "
            "holes, lines, polylines, arcs, splines, notes) changed."
        ))
    return out

def resolve_previous(previous, cfg, history_db=None):
    """Accept a features dict, a DXF path, or ``'saved:<drawing id>'`` and return (label, features)."""
    if isinstance(previous, dict):
        return "previous revision", previous

    if isinstance(previous, str) and previous.startswith("saved:"):
        if history_db is None:
            raise ValueError("A history database is required to compare with a saved revision.")

        found = history_db.latest_revision(previous[6:])

        if not found:
            raise ValueError(f"No saved revision for '{previous[6:]}'.")

        return f"saved revision {found[0]}", found[1]

    return "previous revision", features_from_path(previous, cfg)
