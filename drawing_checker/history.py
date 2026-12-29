"""Store approved drawing features and compare similar parts with SQLite."""
import json, re, sqlite3, math
from .models import Finding

# Specifications a similar approved drawing may state (flag name -> regex over the drawing text).
# The first three reuse the regexes in config/standards.yaml; deburr is defined here.
_DEBURR = r"DEBURR|BREAK\s+(?:ALL\s+)?(?:SHARP\s+)?EDGES?|REMOVE\s+BURRS?"
_SPEC_LABELS = {
    "surface_finish": "surface finish",
    "heat_treatment": "heat treatment",
    "general_tolerance": "a general tolerance note",
    "deburr": "a deburr / edge-break note",
}

def _circle_layout(data):
    """Return normalized pairwise circle-center distances for similarity ranking."""
    circles = getattr(data, "circles", []) or []
    bbox = getattr(data, "bbox", None)

    if not bbox or len(circles) < 2:
        return None

    try:
        xmin, ymin, xmax, ymax = map(float, bbox)
        diagonal = ((xmax - xmin) ** 2 + (ymax - ymin) ** 2) ** 0.5

        if not diagonal or not all(
            math.isfinite(v) for v in (xmin, ymin, xmax, ymax, diagonal)
        ):
            return None

        centers = []
        for circle in circles:
            center = getattr(circle, "center", None)
            if not center or len(center) < 2:
                continue

            x, y = float(center[0]), float(center[1])
            if math.isfinite(x) and math.isfinite(y):
                centers.append((x, y))

        if len(centers) < 2:
            return None

        distances = []
        for i, (x1, y1) in enumerate(centers):
            for x2, y2 in centers[i + 1:]:
                distance = ((x2 - x1) ** 2 + (y2 - y1) ** 2) ** 0.5
                distances.append(round(distance / diagonal, 5))

        return sorted(distances)

    except (TypeError, ValueError, IndexError, OverflowError):
        return None

def _spec_flags(data, cfg=None):
    """Identify specifications using the supplied company configuration."""
    if cfg is None:
        from .engine import load_config
        cfg = load_config()

    text = "\n".join(
        [t.text for t in data.texts]
        + [
            x for d in data.dims
            for x in (d.text_override, d.display_text)
            if x
        ]
    )

    patterns = {
        "surface_finish": cfg["surface_finish_regex"],
        "heat_treatment": cfg["heat_treatment_regex"],
        "general_tolerance": cfg["general_tolerance_regex"],
        "deburr": _DEBURR,
    }

    return {
        name: bool(re.search(rx, text, re.IGNORECASE))
        for name, rx in patterns.items()
    }

def _circle_layout(data):
    """Return normalized pairwise circle-center distances for similarity ranking."""
    circles = getattr(data, "circles", []) or []
    bbox = getattr(data, "bbox", None)

    if not bbox or len(circles) < 2:
        return None

    try:
        xmin, ymin, xmax, ymax = map(float, bbox)
        diagonal = ((xmax - xmin) ** 2 + (ymax - ymin) ** 2) ** 0.5

        if not diagonal or not all(
            math.isfinite(v) for v in (xmin, ymin, xmax, ymax, diagonal)
        ):
            return None

        centers = []
        for circle in circles:
            center = getattr(circle, "center", None)
            if not center or len(center) < 2:
                continue

            x, y = float(center[0]), float(center[1])
            if math.isfinite(x) and math.isfinite(y):
                centers.append((x, y))

        if len(centers) < 2:
            return None

        distances = []
        for i, (x1, y1) in enumerate(centers):
            for x2, y2 in centers[i + 1:]:
                distance = ((x2 - x1) ** 2 + (y2 - y1) ** 2) ** 0.5
                distances.append(round(distance / diagonal, 5))

        return sorted(distances)

    except (TypeError, ValueError, IndexError, OverflowError):
        return None

def _features(data, cfg=None):
    """Reduce extracted CAD data to units, size, hole-diameter, and material features."""
    w = h = 0.0
    if data.bbox:
        w, h = data.bbox[2] - data.bbox[0], data.bbox[3] - data.bbox[1]
    circle_diameters = sorted(round(c.diameter, 2) for c in data.circles)
    return {
        "w": round(max(w, h), 2), "h": round(min(w, h), 2),
        "units": data.units,
        "holes": circle_diameters,
        # These are circular-entity counts, not guaranteed hole counts. Older
        # database rows remain readable because comparison treats this field as optional.
        "hole_count": len(data.circles),
        "circle_layout": _circle_layout(data),
        "material": (data.title_block.get("material") or "").strip().lower(),
        "specs": _spec_flags(data, cfg),    # absent in records stored by older versions
    }


class HistoryDB:
    """SQLite access layer for approved drawing feature records."""

    def __init__(self, path="history.db"):
        """Open or create the history database at ``path``."""
        self.con = sqlite3.connect(path)
        self.con.execute("""CREATE TABLE IF NOT EXISTS drawings(
            id TEXT PRIMARY KEY, category TEXT, approved INTEGER, features TEXT)""")
        self.con.execute("""CREATE TABLE IF NOT EXISTS revisions(
            drawing_id TEXT, revision TEXT, features TEXT, saved_at REAL DEFAULT (strftime('%s','now')),
            PRIMARY KEY(drawing_id, revision))""")

    def add(self, drawing_id, category, data, approved=True, cfg=None):
        """Insert or replace a drawing's extracted features in the database."""
        self.con.execute("INSERT OR REPLACE INTO drawings VALUES(?,?,?,?)",
                         (drawing_id, category, int(approved), json.dumps(_features(data, cfg))))
        self.con.commit()

    def save_revision(self, drawing_id, revision, features):
        """Store the comparable features of one revision of a drawing."""
        self.con.execute("INSERT OR REPLACE INTO revisions(drawing_id, revision, features) VALUES(?,?,?)",
                         (drawing_id, revision, json.dumps(features)))
        self.con.commit()

    def latest_revision(self, drawing_id):
        """Return (revision, features) of the most recently saved revision, or None."""
        row = self.con.execute("SELECT revision, features FROM revisions WHERE drawing_id=? "
                               "ORDER BY saved_at DESC, rowid DESC LIMIT 1", (drawing_id,)).fetchone()
        return (row[0], json.loads(row[1])) if row else None

    def list_revisions(self, drawing_id):
        """Return saved revision labels of a drawing, oldest first."""
        return [r[0] for r in self.con.execute(
            "SELECT revision FROM revisions WHERE drawing_id=? ORDER BY saved_at, rowid", (drawing_id,))]

    def list(self):
        """Return stored reference drawings for the API."""
        return [{"id": r[0], "category": r[1], "approved": bool(r[2])}
                for r in self.con.execute("SELECT id,category,approved FROM drawings ORDER BY id")]

    def delete(self, drawing_id):
        """Delete one reference drawing; returns True if it existed."""
        cur = self.con.execute("DELETE FROM drawings WHERE id=?", (drawing_id,))
        self.con.commit()
        return cur.rowcount > 0
    
    def similar(self, category, feats, size_tol, k):
        """Return approved drawings ranked by size and available circle layout."""
        rows = self.con.execute(
            "SELECT id, features FROM drawings WHERE category=? AND approved=1",
            (category,),
        ).fetchall()

        scored = []

        current_layout = feats.get("circle_layout")

        for did, raw_features in rows:
            f = json.loads(raw_features)

            if feats.get("units") and f.get("units") != feats["units"]:
                continue

            current_w = feats.get("w", 0)
            current_h = feats.get("h", 0)
            ref_w = f.get("w", 0)
            ref_h = f.get("h", 0)

            if not current_w or not current_h or not ref_w or not ref_h:
                continue

            dw = abs(ref_w - current_w) / current_w
            dh = abs(ref_h - current_h) / current_h

            if dw > size_tol or dh > size_tol:
                continue

            size_score = dw + dh
            geometry_score = 0.0

            reference_layout = f.get("circle_layout")

            # Geometry is only an additional ranking signal.
            # Missing geometry in either record keeps size-only compatibility.
            if current_layout and reference_layout:
                if len(current_layout) == len(reference_layout):
                    geometry_score = sum(
                        abs(a - b)
                        for a, b in zip(current_layout, reference_layout)
                    ) / max(len(current_layout), 1)
                else:
                    geometry_score = 1.0

            total_score = size_score + geometry_score

            scored.append((total_score, did, f))

        scored.sort(key=lambda item: (item[0], item[1]))

        return [(did, features) for _, did, features in scored[:k]]

def compare_history(data, cfg, category, db):
    """Suggest review when similar approved drawings differ from the current part."""
    hc = cfg["history"]
    feats = _features(data, cfg)
    refs = db.similar(category, feats, hc["size_similarity"], hc["top_k"])
    if len(refs) < hc["min_refs"]:
        return [], len(refs)
    out = []
    ref_dias = [set(f["holes"]) for _, f in refs]
    all_ref = set().union(*ref_dias)
    for dia in sorted(set(feats["holes"])):
        if all_ref and dia not in all_ref:
            ids = ", ".join(d for d, _ in refs)
            out.append(Finding(
                "SUGGESTION", "H001", "Hole diameter differs from similar approved parts",
                f"Ø{dia:g} does not appear in any similar approved drawing (refs: {ids}; "
                f"their hole diameters: {sorted(all_ref)}). The engineer should verify. Do not auto-replace.",
                evidence=f"refs={ids}"))
    mats = {f["material"] for _, f in refs if f.get("material")}
    if feats["material"] and mats and feats["material"] not in mats:
        out.append(Finding("SUGGESTION", "H002", "Material differs from similar parts",
                           f"Similar approved parts use {sorted(mats)}, but this drawing specifies '{feats['material']}'."))

    # Newer feature records include circular-entity counts. Do not compare old
    # rows that predate this field, and only flag when all selected references
    # agree on one count. This remains a review suggestion, not a design error.
    reference_counts = [f.get("hole_count") for _, f in refs]
    if (reference_counts and all(count is not None for count in reference_counts)
            and len(set(reference_counts)) == 1
            and feats["hole_count"] != reference_counts[0]):
        ids = ", ".join(d for d, _ in refs)
        out.append(Finding(
            "SUGGESTION", "H003", "Circular feature count differs from similar approved parts",
            (
                f"This drawing contains {feats['hole_count']} circular entities, while "
                f"the selected similar approved drawings ({ids}) each contain "
                f"{reference_counts[0]}. Circular entities may not all be holes; "
                "confirm the component match and intended feature count. No geometry was changed."
            ),
            evidence=f"current_count={feats['hole_count']}; reference_counts={reference_counts}; refs={ids}",
        ))
    # H004: a specification that (almost) all similar approved drawings state but this one does not.
    for flag, label in _SPEC_LABELS.items():
        known = [(did, f["specs"][flag]) for did, f in refs if flag in f.get("specs", {})]
        if len(known) < hc["min_refs"] or feats["specs"][flag]:
            continue
        having = [did for did, has in known if has]
        if len(having) / len(known) >= hc.get("spec_agreement", 0.8):
            ids = ", ".join(having)
            out.append(Finding(
                "SUGGESTION", "H004", f"Similar approved parts state {label}",
                f"{len(having)} of {len(known)} similar approved drawings state {label} (refs: {ids}); "
                "this drawing does not. The engineer should decide whether it is needed.",
                evidence=f"refs={ids}",
                suggested_verification="Compare with the referenced drawings. Nothing is added automatically."))
    return out, len(refs)
