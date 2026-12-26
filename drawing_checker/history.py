"""Store approved drawing features and compare similar parts with SQLite."""
import json, re, sqlite3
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


def _spec_flags(data):
    """Which specifications the drawing states, from its text (CAD text and dimension text)."""
    from .engine import load_config              # imported here: engine imports this module
    cfg = load_config()
    text = "\n".join([t.text for t in data.texts]
                     + [x for d in data.dims for x in (d.text_override, d.display_text) if x])
    patterns = {"surface_finish": cfg["surface_finish_regex"], "heat_treatment": cfg["heat_treatment_regex"],
                "general_tolerance": cfg["general_tolerance_regex"], "deburr": _DEBURR}
    return {name: bool(re.search(rx, text, re.IGNORECASE)) for name, rx in patterns.items()}


def _features(data):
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
        "material": (data.title_block.get("material") or "").strip().lower(),
        "specs": _spec_flags(data),     # absent in records stored by older versions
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

    def add(self, drawing_id, category, data, approved=True):
        """Insert or replace a drawing's extracted features in the database."""
        self.con.execute("INSERT OR REPLACE INTO drawings VALUES(?,?,?,?)",
                         (drawing_id, category, int(approved), json.dumps(_features(data))))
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
        """Return the closest approved drawings within a relative size threshold."""
        rows = self.con.execute(
            "SELECT id, features FROM drawings WHERE category=? AND approved=1", (category,)).fetchall()
        scored = []
        for did, f in rows:
            f = json.loads(f)
            if feats.get("units") and f.get("units") != feats["units"]:
                continue
            if not feats["w"] or not f["w"]:
                continue
            dw = abs(f["w"] - feats["w"]) / feats["w"]
            dh = abs(f["h"] - feats["h"]) / max(feats["h"], 1e-9)
            if dw <= size_tol and dh <= size_tol:
                scored.append((dw + dh, did, f))
        scored.sort(key=lambda x: x[0])
        return [(d, f) for _, d, f in scored[:k]]


def compare_history(data, cfg, category, db):
    """Suggest review when similar approved drawings differ from the current part."""
    hc = cfg["history"]
    feats = _features(data)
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
