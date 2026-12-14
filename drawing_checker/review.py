"""Store finding decisions, review runs, and sign-off records in SQLite."""
import json, sqlite3, time

STATUSES = ("open", "accepted", "rejected", "not_applicable", "corrected")


class ReviewStore:
    """Database operations for review runs and remembered decisions."""

    def __init__(self, path="reviews.db"):
        """Open the review database and create its tables when needed."""
        self.con = sqlite3.connect(path, check_same_thread=False)
        self.con.executescript("""
        CREATE TABLE IF NOT EXISTS runs(id INTEGER PRIMARY KEY AUTOINCREMENT, filename TEXT, category TEXT,
            created REAL, findings TEXT, source TEXT, signoff TEXT, signed_at REAL);
        CREATE TABLE IF NOT EXISTS decisions(drawing TEXT, fkey TEXT, status TEXT, note TEXT, reviewer TEXT,
            at REAL, PRIMARY KEY(drawing, fkey));""")

    # --- runs ---
    def save_run(self, filename, category, findings, source=""):
        """Save a verification run and return its database ID."""
        cur = self.con.execute("INSERT INTO runs(filename,category,created,findings,source) VALUES(?,?,?,?,?)",
                               (filename, category, time.time(),
                                json.dumps([f.to_dict() for f in findings]), source))
        self.con.commit()
        return cur.lastrowid

    def get_run(self, run_id):
        """Return one run as a dictionary, or ``None`` if it does not exist."""
        r = self.con.execute("SELECT id,filename,category,created,findings,source,signoff,signed_at "
                             "FROM runs WHERE id=?", (run_id,)).fetchone()
        if not r:
            return None
        return {"id": r[0], "filename": r[1], "category": r[2], "created": r[3],
                "findings": json.loads(r[4]), "source": r[5], "signoff": r[6], "signed_at": r[7]}

    def list_runs(self, limit=50):
        """Return recent run summaries for the GUI and web run-history page."""
        return self.con.execute("SELECT id,filename,category,created,signoff FROM runs "
                                "ORDER BY id DESC LIMIT ?", (limit,)).fetchall()

    def delete_run(self, run_id):
        run = self.get_run(run_id)
        
        if not run:
            return None

        source = run["source"]

        self.con.execute("DELETE FROM runs WHERE id=?", (run_id,))
        self.con.commit()

        return source

    def update_finding(self, run_id, idx, status, note=""):
        """Update a finding's review status and optional engineer note."""
        run = self.get_run(run_id)
        if status not in STATUSES:
            raise ValueError("bad status")
        fs = run["findings"]
        fs[idx]["status"], fs[idx]["note"] = status, note
        self.con.execute("UPDATE runs SET findings=? WHERE id=?", (json.dumps(fs), run_id))
        self.con.commit()

    def sign_off(self, run_id, engineer):
        """Record final sign-off only after all ERROR findings are resolved."""
        run = self.get_run(run_id)
        blocking = [f for f in run["findings"] if f["severity"] == "ERROR" and f["status"] == "open"]
        if blocking:
            raise ValueError(f"{len(blocking)} ERROR finding(s) are still open; resolve them before sign-off.")
        if not engineer.strip():
            raise ValueError("Engineer name is required.")
        self.con.execute("UPDATE runs SET signoff=?, signed_at=? WHERE id=?", (engineer.strip(), time.time(), run_id))
        self.con.commit()

    # --- remembered decisions (e.g. "not applicable" persists on the next revision) ---
    def remember(self, drawing, finding, reviewer=""):
        """Persist a decision key for reuse on a later run of the same drawing."""
        self.con.execute("INSERT OR REPLACE INTO decisions VALUES(?,?,?,?,?,?)",
                         (drawing, finding.key(), finding.status, finding.note, reviewer, time.time()))
        self.con.commit()

    def apply_remembered(self, drawing, findings):
        """Apply previously stored decisions to matching findings in place."""
        for f in findings:
            r = self.con.execute("SELECT status,note FROM decisions WHERE drawing=? AND fkey=?",
                                 (drawing, f.key())).fetchone()
            if r:
                f.status, f.note = r
        return findings
