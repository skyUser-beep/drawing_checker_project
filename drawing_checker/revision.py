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
    return {
        "title_block": {k: (data.title_block.get(k) or "").strip() for k in
                        ("material", "drawing_no", "revision", "scale", "units")},
        "size": size,
        "dimensions": sorted(dimensions, key=lambda x: (x["type"], x["value"])),
        "holes": sorted(({"x": round(c.center[0], 3), "y": round(c.center[1], 3), "d": round(c.diameter, 3)}
                         for c in data.circles), key=lambda h: (h["x"], h["y"])),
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


def compare_revisions(old, new, cfg=None):
    """Compare two feature dicts (old revision first) and return findings."""
    out = []
    old_tb, new_tb = old["title_block"], new["title_block"]
    for field in _TRACKED_FIELDS:
        if old_tb.get(field) != new_tb.get(field):
            out.append(Finding("WARNING", "REV001", f"{field.replace('_', ' ').title()} changed",
                               f"{field.replace('_', ' ')} changed from '{old_tb.get(field) or 'empty'}' to "
                               f"'{new_tb.get(field) or 'empty'}'.",
                               evidence=f"{old_tb.get(field)!r} -> {new_tb.get(field)!r}"))
    if old["size"] != new["size"] and old["size"] and new["size"]:
        out.append(Finding("WARNING", "REV005", "Overall size changed",
                           f"The outline changed from {old['size'][0]:g} x {old['size'][1]:g} to "
                           f"{new['size'][0]:g} x {new['size'][1]:g}.",
                           evidence=f"{old['size']} -> {new['size']}"))
    for kind, dtype, before, after in _diff_dimensions(old["dimensions"], new["dimensions"]):
        if kind == "changed":
            message, evidence = f"A {dtype} dimension changed from {before:g} to {after:g}.", f"{before:g} -> {after:g}"
        elif kind == "removed":
            message, evidence = f"A {dtype} dimension of {before:g} was removed.", f"{before:g} removed"
        else:
            message, evidence = f"A {dtype} dimension of {after:g} was added.", f"{after:g} added"
        out.append(Finding("WARNING" if kind == "changed" else "SUGGESTION", "REV002",
                           f"Dimension {kind}", message, evidence=evidence))
    extent = max(new["size"] or old["size"] or [0, 0])
    moved, resized, removed, added = _diff_holes(old["holes"], new["holes"], max(1.0, 0.02 * extent),
                                                 0.25 * extent)
    for before, after in moved:
        out.append(Finding("WARNING", "REV003", "Hole moved",
                           f"A \u00d8{after['d']:g} hole moved from ({before['x']:g}, {before['y']:g}) to "
                           f"({after['x']:g}, {after['y']:g}).", location=(after["x"], after["y"])))
    for before, after in resized:
        out.append(Finding("WARNING", "REV003", "Hole diameter changed",
                           f"The hole at ({after['x']:g}, {after['y']:g}) changed from \u00d8{before['d']:g} to "
                           f"\u00d8{after['d']:g}.", location=(after["x"], after["y"])))
    for hole in removed:
        out.append(Finding("WARNING", "REV003", "Hole removed",
                           f"The \u00d8{hole['d']:g} hole at ({hole['x']:g}, {hole['y']:g}) is no longer present."))
    for hole in added:
        out.append(Finding("WARNING", "REV003", "Hole added",
                           f"A new \u00d8{hole['d']:g} hole appears at ({hole['x']:g}, {hole['y']:g}).",
                           location=(hole["x"], hole["y"])))
    for note in sorted(set(old["notes"]) - set(new["notes"]))[:10]:
        out.append(Finding("SUGGESTION", "REV004", "Note removed", f"The note '{note}' is no longer present."))
    for note in sorted(set(new["notes"]) - set(old["notes"]))[:10]:
        out.append(Finding("SUGGESTION", "REV004", "Note added", f"A new note appears: '{note}'."))
    if out and old_tb.get("revision") == new_tb.get("revision"):
        out.insert(0, Finding("WARNING", "REV001", "Revision label not updated",
                              f"The drawing changed, but the revision is still '{new_tb.get('revision') or 'empty'}'."))
    elif old_tb.get("revision") != new_tb.get("revision"):
        out.append(Finding("SUGGESTION", "REV001", "Revision label updated",
                           f"Revision changed from '{old_tb.get('revision') or 'empty'}' to "
                           f"'{new_tb.get('revision') or 'empty'}'."))
    if not out:
        out.append(Finding("SUGGESTION", "REV006", "No differences found",
                           "None of the compared features (title block, size, dimensions, holes, notes) changed."))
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
