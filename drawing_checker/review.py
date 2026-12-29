"""Store finding decisions, review runs, and sign-off records in SQLite."""
import json, os, sqlite3, time

STATUSES = ("open", "accepted", "rejected", "not_applicable", "corrected")


class ReviewStore:
    """Database operations for review runs and remembered decisions."""

    def __init__(self, path="reviews.db"):
        """Open the review database and create its tables when needed."""
        existing_database = path != ":memory:" and os.path.isfile(path)
        self.con = sqlite3.connect(path, check_same_thread=False)
        self.con.executescript("""
        CREATE TABLE IF NOT EXISTS runs(id INTEGER PRIMARY KEY AUTOINCREMENT, filename TEXT, category TEXT,
            created REAL, findings TEXT, source TEXT, signoff TEXT, signed_at REAL,
            image_kind TEXT NOT NULL DEFAULT 'drawing');
        CREATE TABLE IF NOT EXISTS decisions(drawing TEXT, fkey TEXT, status TEXT, note TEXT, reviewer TEXT,
            at REAL, PRIMARY KEY(drawing, fkey));""")
        columns = {
            row[1] for row in self.con.execute("PRAGMA table_info(runs)")
        }
        if "image_kind" not in columns:
            if existing_database:
                stamp = time.strftime("%Y%m%d-%H%M%S")
                backup_path = f"{path}.phase1-pre-migration.{stamp}.bak"
                if os.path.exists(backup_path):
                    raise FileExistsError(
                        f"Refusing to overwrite review database backup: {backup_path}"
                    )
                with sqlite3.connect(backup_path) as backup:
                    self.con.backup(backup)
                    result = backup.execute("PRAGMA integrity_check").fetchone()[0]
                    if result != "ok":
                        raise RuntimeError(
                            f"Review database backup failed integrity check: {result}"
                        )
            self.con.execute(
                "ALTER TABLE runs ADD COLUMN image_kind TEXT NOT NULL DEFAULT 'drawing'"
            )
            self.con.commit()

    # runs
    def save_run(self, filename, category, findings, source="", image_kind="drawing"):
        """Save a verification run and return its database ID."""
        if image_kind not in ("drawing", "cad_inspection"):
            raise ValueError(f"Unsupported image kind '{image_kind}'.")
        cur = self.con.execute(
            "INSERT INTO runs(filename,category,created,findings,source,image_kind) "
            "VALUES(?,?,?,?,?,?)",
            (
                filename,
                category,
                time.time(),
                json.dumps([f.to_dict() for f in findings]),
                source,
                image_kind,
            ),
        )
        self.con.commit()
        return cur.lastrowid

    def get_run(self, run_id):
        """Return one run as a dictionary, or ``None`` if it does not exist."""
        r = self.con.execute("SELECT id,filename,category,created,findings,source,signoff,signed_at,image_kind "
                             "FROM runs WHERE id=?", (run_id,)).fetchone()
        if not r:
            return None
        return {"id": r[0], "filename": r[1], "category": r[2], "created": r[3],
                "findings": json.loads(r[4]), "source": r[5], "signoff": r[6],
                "signed_at": r[7], "image_kind": r[8]}

    def list_runs(self, limit=50):
        """Return recent run summaries for the GUI and web run-history page."""
        return self.con.execute("SELECT id,filename,category,created,signoff,image_kind FROM runs "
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
        if run is None:
            raise ValueError(f"Review run {run_id} was not found.")
            
        if status not in STATUSES:
            raise ValueError("bad status")
                
        findings = run["findings"]

        if not isinstance(idx, int) or isinstance(idx, bool):
            raise ValueError("Finding index must be an integer.")
            
        if idx < 0 or idx >= len(findings):
            raise IndexError(f"Finding index {idx} is out of range.")

        findings[idx]["status"] = status
        findings[idx]["note"] = note

        self.con.execute(
            "UPDATE runs SET findings=? WHERE id=?",
            (json.dumps(findings), run_id),
        )
        self.con.commit()

    def sign_off(self, run_id, engineer):
        """Record final sign-off only after every finding has a review decision."""
        run = self.get_run(run_id)
        
        if run is None:
            raise ValueError(f"Review run {run_id} was not found.")
            
        if run["image_kind"] == "cad_inspection":
            raise ValueError(
                "CAD inspection images require their dedicated manual review workflow; "
                "2D drawing sign-off is not available."
            )
        blocking = [f for f in run["findings"] if f["status"] == "open"]
        if blocking:
            by_severity = {
                severity: sum(f["severity"] == severity for f in blocking)
                for severity in ("ERROR", "WARNING", "SUGGESTION")
            }
            raise ValueError(
                f"{len(blocking)} finding(s) remain unreviewed "
                f"({by_severity['ERROR']} errors, {by_severity['WARNING']} warnings, "
                f"{by_severity['SUGGESTION']} suggestions); review every finding before sign-off."
            )
        if not engineer.strip():
            raise ValueError("Engineer name is required.")
        self.con.execute("UPDATE runs SET signoff=?, signed_at=? WHERE id=?", (engineer.strip(), time.time(), run_id))
        self.con.commit()

    # remembered decisions (e.g. "not applicable" persists on the next revision) 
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
