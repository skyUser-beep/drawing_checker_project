"""Store finding decisions, review runs, and sign-off records in SQLite."""
import json, os, sqlite3, time, uuid, threading, functools

STATUSES = ("open", "accepted", "rejected", "not_applicable", "corrected")

def synchronized(method):
    """Serialize access to the shared SQLite connection."""
    @functools.wraps(method)
    def wrapper(self, *args, **kwargs):
        with self._db_lock:
            return method(self, *args, **kwargs)
    return wrapper



class ReviewStore:
    """Database operations for review runs and remembered decisions."""

    def __init__(self, path="reviews.db"):
        """Open the review database and create its tables when needed."""
        self._db_lock = threading.RLock()
        existing_database = path != ":memory:" and os.path.isfile(path)
        self.con = sqlite3.connect(path, check_same_thread=False, timeout=30)
        self.con.executescript("""
        CREATE TABLE IF NOT EXISTS runs(id INTEGER PRIMARY KEY AUTOINCREMENT, filename TEXT, category TEXT,
            created REAL, findings TEXT, source TEXT, signoff TEXT, signed_at REAL,
            image_kind TEXT NOT NULL DEFAULT 'drawing');
        CREATE TABLE IF NOT EXISTS decisions(drawing TEXT, fkey TEXT, status TEXT, note TEXT, reviewer TEXT,
            at REAL, PRIMARY KEY(drawing, fkey));
        CREATE TABLE IF NOT EXISTS review_audit(
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            run_id INTEGER NOT NULL,
            finding_id TEXT NOT NULL,
            previous_status TEXT NOT NULL,
            new_status TEXT NOT NULL,
            reviewer TEXT DEFAULT '',
            note TEXT DEFAULT '',
            changed_at REAL NOT NULL
        );""")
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
    @synchronized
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

    @synchronized
    def get_run(self, run_id):
        """Return one run and ensure every finding has a stable ID."""
        r = self.con.execute(
            "SELECT id,filename,category,created,findings,source,signoff,signed_at,image_kind "
            "FROM runs WHERE id=?",
            (run_id,),
        ).fetchone()

        if not r:
            return None

        findings = json.loads(r[4] or "[]")
        changed = False
        seen_ids = set()

        for finding in findings:
            finding_id = finding.get("finding_id")

            if not finding_id or finding_id in seen_ids:
                finding_id = str(uuid.uuid4())
                finding["finding_id"] = finding_id
                changed = True

            seen_ids.add(finding_id)

        if changed:
            self.con.execute(
                "UPDATE runs SET findings=? WHERE id=?",
                (json.dumps(findings), run_id),
            )
            self.con.commit()

        return {
            "id": r[0],
            "filename": r[1],
            "category": r[2],
            "created": r[3],
            "findings": findings,
            "source": r[5],
            "signoff": r[6],
            "signed_at": r[7],
            "image_kind": r[8],
        }

    @synchronized
    def list_runs(self, limit=50):
        """Return recent run summaries for the GUI and web run-history page."""
        return self.con.execute("SELECT id,filename,category,created,signoff,image_kind FROM runs "
                                "ORDER BY id DESC LIMIT ?", (limit,)).fetchall()

    @synchronized
    def delete_run(self, run_id):
        run = self.get_run(run_id)
        
        if not run:
            return None

        source = run["source"]

        self.con.execute(
            "DELETE FROM review_audit WHERE run_id=?",
            (run_id,),
        )

        self.con.execute("DELETE FROM runs WHERE id=?", (run_id,))
        self.con.commit()

        return source
    
    @synchronized
    def update_finding(self, run_id, idx, status, note="", reviewer=""):
        """Update a finding and record its review audit history."""
        run = self.get_run(run_id)

        if run is None:
            raise ValueError(f"Review run {run_id} was not found.")

        if status not in STATUSES:
            raise ValueError("bad status")

        findings = run["findings"]

        if isinstance(idx, str):
            matches = [
                i for i, finding in enumerate(findings)
                if finding.get("finding_id") == idx
            ]

            if not matches:
                raise ValueError(f"Finding ID '{idx}' was not found.")

            idx = matches[0]

        elif not isinstance(idx, int) or isinstance(idx, bool):
            raise ValueError(
                "Finding selector must be an integer index or string ID."
            )

        if idx < 0 or idx >= len(findings):
            raise IndexError(f"Finding index {idx} is out of range.")

        finding = findings[idx]
        previous_status = finding.get("status", "open")
        finding_id = finding["finding_id"]

        finding["status"] = status
        finding["note"] = note

        with self.con:
            self.con.execute(
                "UPDATE runs SET findings=? WHERE id=?",
                (json.dumps(findings), run_id),
            )

            self.con.execute(
                """
                INSERT INTO review_audit(
                    run_id, finding_id, previous_status,
                    new_status, reviewer, note, changed_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    run_id,
                    finding_id,
                    previous_status,
                    status,
                    reviewer.strip(),
                    note,
                    time.time(),
                ),
            )

    @synchronized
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

    @synchronized
    def get_audit_history(self, run_id):
        """Return review changes for a run, oldest first."""
        rows = self.con.execute(
            """
            SELECT finding_id, previous_status, new_status,
                   reviewer, note, changed_at
            FROM review_audit
            WHERE run_id=?
            ORDER BY id ASC
            """,
            (run_id,),
        ).fetchall()

        return [
            {
                "finding_id": row[0],
                "previous_status": row[1],
                "new_status": row[2],
                "reviewer": row[3],
                "note": row[4],
                "changed_at": row[5],
            }
            for row in rows
        ]

    # remembered decisions (e.g. "not applicable" persists on the next revision) 
    @synchronized
    def remember(self, drawing, finding, reviewer=""):
        """Persist a decision key for reuse on a later run of the same drawing."""
        self.con.execute("INSERT OR REPLACE INTO decisions VALUES(?,?,?,?,?,?)",
                         (drawing, finding.key(), finding.status, finding.note, reviewer, time.time()))
        self.con.commit()

    @synchronized
    def apply_remembered(self, drawing, findings):
        """Apply previously stored decisions to matching findings in place."""
        remembered = {
            row[0]: (row[1], row[2])
            for row in self.con.execute(
                "SELECT fkey,status,note FROM decisions WHERE drawing=?",
                (drawing,),
            )
        }
        for f in findings:
            decision = remembered.get(f.key())
            if decision is None and f.page_number is not None:
                matching_pages = [
                    item for item in findings
                    if item.page_number is not None
                    and item.code == f.code
                    and item.message[:60] == f.message[:60]
                ]
                legacy_decisions = [
                    value
                    for key, value in remembered.items()
                    if len(key.split("|", 2)) == 3
                    and key.split("|", 2)[0] == f.code
                    and not key.split("|", 2)[1].startswith("page=")
                    and key.split("|", 2)[2] == f.message[:60]
                ]
                if len(matching_pages) == 1 and len(legacy_decisions) == 1:
                    decision = legacy_decisions[0]
            if decision:
                f.status, f.note = decision
        return findings
