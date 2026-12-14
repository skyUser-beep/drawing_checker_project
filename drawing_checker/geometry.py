"""Check CAD dimensions and geometry for common drawing issues."""
import re
from .models import Finding

DIA_RE = re.compile(r"(?:Ø|⌀|%%c|DIA\.?|φ)\s*([\d.]+)", re.I)


def _stated_diameters(data):
    """Read diameter values from text callouts such as ``Ø12`` or ``2X %%c12``."""
    vals = []
    for t in data.texts:
        for m in DIA_RE.finditer(t.text):
            try:
                vals.append(float(m.group(1)))
            except ValueError:
                pass
    return vals


def run_geometry(data, cfg, category):
    """Compare CAD dimensions, circles, and outline geometry."""
    tol = cfg["match_tolerance"]
    cat = cfg["categories"].get(category, cfg["categories"]["default"])
    out = []

    # G001: hole has no diameter dimension or callout.
    # A diameter/radius dimension is linked to a circle by POSITION
    # (its definition points lie on the circle). A text callout (Ø12) is matched by value only.
    text_dias = _stated_diameters(data)
    for c in data.circles:
        has_dim = False
        for d in data.dims:
            if d.dtype in ("diameter", "radius"):
                for (x, y) in d.key_points:
                    dist = ((x - c.center[0]) ** 2 + (y - c.center[1]) ** 2) ** 0.5
                    if abs(dist - c.radius) <= max(tol * 5, 0.02 * c.radius):
                        has_dim = True
        if not has_dim and not any(abs(c.diameter - s) <= tol for s in text_dias):
            out.append(Finding(
                "ERROR", "G001", "Missing hole specification",
                f"Hole Ø{c.diameter:g} was detected but no diameter dimension or callout was found for it.",
                location=c.center,
                evidence=f"center=({c.center[0]:.1f}, {c.center[1]:.1f}), measured Ø{c.diameter:g}"))

    # G002: dimension text override does not match the geometry
    for d in data.dims:
        if d.text_override and d.measurement is not None:
            nums = re.findall(r"\d+(?:\.\d+)?", d.text_override.replace("<>", ""))
            if nums and not any(abs(float(n) - d.measurement) <= tol for n in nums):
                out.append(Finding(
                    "ERROR", "G002", "Dimension value overridden",
                    f"Dimension text reads '{d.text_override}' but the actual geometry measures {d.measurement:g}.",
                    location=d.pos,
                    evidence=f"displayed={d.text_override}, measured={d.measurement:g}"))

    # G003: duplicate dimensions (same type, same points)
    seen = {}
    for d in data.dims:
        if not d.key_points:
            continue
        k = (d.dtype, d.key_points)
        if k in seen:
            out.append(Finding("WARNING", "G003", "Duplicate dimension",
                               f"The same feature carries a duplicate {d.dtype} dimension.",
                               location=d.pos))
        seen[k] = d

    # G004: hole edge distance
    factor = cat.get("min_edge_distance_factor", 0)
    if factor and data.bbox:
        x0, y0, x1, y1 = data.bbox
        for c in data.circles:
            cx, cy = c.center
            edge = min(cx - c.radius - x0, x1 - (cx + c.radius),
                       cy - c.radius - y0, y1 - (cy + c.radius))
            need = factor * c.diameter
            if edge < -tol:
                continue  # circle is outside the outline (probably another view) - skip
            if edge < need:
                out.append(Finding(
                    "WARNING", "G004", "Hole too close to edge",
                    f"Hole Ø{c.diameter:g} has an edge distance of {edge:.1f}; recommended >= {need:.1f} "
                    f"({factor} x Ø).", location=c.center))

    # G005: symmetry hint (we do not assume symmetry, we only inform the engineer)
    if data.bbox and len(data.circles) == 2:
        x0, _, x1, _ = data.bbox
        a, b = sorted(data.circles, key=lambda c: c.center[0])
        left, right = a.center[0] - x0, x1 - b.center[0]
        if abs(left - right) > tol and abs(a.center[1] - b.center[1]) <= tol:
            out.append(Finding(
                "SUGGESTION", "G005", "Holes not symmetric",
                f"Two holes lie on one line but the left margin is {left:.1f} and the right margin is {right:.1f}. "
                "If symmetry is a design requirement, please verify.",
                location=a.center))
    return out
