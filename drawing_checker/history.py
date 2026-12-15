"""Store approved drawing features and compare similar parts with SQLite."""
import json, sqlite3
from .models import Finding


def _features(data):
    """Reduce extracted CAD data to size, hole-diameter, and material features."""
    w = h = 0.0
    if data.bbox:
        w, h = data.bbox[2] - data.bbox[0], data.bbox[3] - data.bbox[1]
    return {
        "w": round(max(w, h), 2), "h": round(min(w, h), 2),
        "holes": sorted(round(c.diameter, 2) for c in data.circles),
        "material": (data.title_block.get("material") or "").strip().lower(),
    }


class HistoryDB:
    """SQLite access layer for approved drawing feature records."""

    def __init__(self, path="history.db"):
        """Open or create the history database at ``path``."""
        self.con = sqlite3.connect(path)
        self.con.execute("""CREATE TABLE IF NOT EXISTS drawings(
            id TEXT PRIMARY KEY, category TEXT, approved INTEGER, features TEXT)""")

    def add(self, drawing_id, category, data, approved=True):
        """Insert or replace a drawing's extracted features in the database."""
        self.con.execute("INSERT OR REPLACE INTO drawings VALUES(?,?,?,?)",
                         (drawing_id, category, int(approved), json.dumps(_features(data))))
        self.con.commit()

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
    mats = {f["material"] for _, f in refs if f["material"]}
    if feats["material"] and mats and feats["material"] not in mats:
        out.append(Finding("SUGGESTION", "H002", "Material differs from similar parts",
                           f"Similar approved parts use {sorted(mats)}, but this drawing specifies '{feats['material']}'."))
    return out, len(refs)
