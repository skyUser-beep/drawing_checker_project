"""Local FastAPI application for drawing verification and review."""
import os, shutil, tempfile
from datetime import datetime
from fastapi import FastAPI, File, Form, UploadFile, HTTPException, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse
from .auth import add_auth
from .engine import load_config, verify, load_drawing, SUPPORTED
from .history import HistoryDB
from .extractor import extract
from .models import Finding
from .report import build_html
from .review import ReviewStore
from .check_outcomes import (
    collect_check_outcomes,
    delete_check_outcomes,
    load_check_outcomes,
    save_check_outcomes,
)
from .ui import shell, esc
import html

DATA_DIR = os.environ.get("DC_DATA_DIR", "data")
ACCEPT = ".dxf,.dwg,.pdf,.jpg,.jpeg,.png,.tif,.tiff,.bmp"
IMAGE_KINDS = ("drawing", "cad_inspection")
CATEGORIES = [("bracket", "Bracket", "Brackets, mounts, clips"), ("plate", "Plate", "Plates, covers, panels"),
              ("shaft", "Shaft", "Shafts, pins, spindles"), ("gear", "Gear", "Gears, splines, sprockets"),
              ("frame", "Frame", "Frames and structures"), ("default", "General", "Any other part")]

HOME_JS = """
const dz=document.getElementById('dz'),fi=document.getElementById('file'),ch=document.getElementById('chosen');
function show(f){if(!f)return;ch.hidden=false;ch.textContent='\\u2713 '+f.name+'  ('+(f.size/1024).toFixed(0)+' KB)'}
fi.addEventListener('change',()=>show(fi.files[0]));
['dragenter','dragover'].forEach(e=>dz.addEventListener(e,ev=>{ev.preventDefault();dz.classList.add('drag')}));
['dragleave','drop'].forEach(e=>dz.addEventListener(e,ev=>{ev.preventDefault();dz.classList.remove('drag')}));
dz.addEventListener('drop',ev=>{if(ev.dataTransfer.files.length){fi.files=ev.dataTransfer.files;show(fi.files[0])}});
document.getElementById('f').addEventListener('submit',()=>document.getElementById('busy').classList.add('on'));
"""

ICON_UP = ("<svg class='dz-icon' viewBox='0 0 24 24' fill='none' stroke='currentColor' stroke-width='1.6' stroke-linecap='round' "
           "stroke-linejoin='round'><path d='M12 16V4m0 0l-4 4m4-4l4 4'/><path d='M4 15v3a2 2 0 002 2h12a2 2 0 002-2v-3'/></svg>")


def _fmt_time(ts):
    """Format a stored Unix timestamp for run-history tables."""
    return datetime.fromtimestamp(ts).strftime("%d %b %Y, %H:%M") if ts else ""


def create_app(data_dir=DATA_DIR):
    """Create the FastAPI app and its local storage connections."""
    os.makedirs(data_dir, exist_ok=True)
    app = FastAPI(title="Drawing Checker")
    add_auth(app)
    cfg = load_config()
    store = ReviewStore(os.path.join(data_dir, "reviews.db"))
    hist_path = os.path.join(data_dir, "history.db")
    up_dir = os.path.join(data_dir, "uploads"); os.makedirs(up_dir, exist_ok=True)

    def page(title, body, active="", script=""):
        """Render a web page using the shared UI shell."""
        return HTMLResponse(shell(title, body, active=active, script=script))

    def run_summary(run):
        """Count all open findings for the run-history status."""
        fs = run["findings"]
        summary = {
            severity: sum(
                f["severity"] == severity and f["status"] == "open"
                for f in fs
            )
            for severity in ("ERROR", "WARNING", "SUGGESTION")
        }
        summary["unresolved"] = sum(f["status"] == "open" for f in fs)
        return summary

    def status_pill(run):
        """Return the HTML status badge shown in run lists."""
        if run["signoff"]:
            return f"<span class='pill ok'>Signed: {esc(run['signoff'])}</span>"
        unresolved = run_summary(run)["unresolved"]
        return (
            f"<span class='pill err'>{unresolved} unresolved finding"
            f"{'s' if unresolved != 1 else ''}</span>"
            if unresolved
            else "<span class='pill warn'>No unresolved findings</span>"
        )

    # errors: friendly page for browsers, JSON for the API
    @app.exception_handler(HTTPException)
    async def http_error(request: Request, exc: HTTPException):
        """Return API JSON errors or a readable browser error page."""
        if request.url.path.startswith("/api"):
            return JSONResponse({"detail": exc.detail}, status_code=exc.status_code)
        body = (f"<div class='card errbox'><div class='big'>&#9888;&#65039;</div><h1>Something went wrong</h1>"
                f"<p class='lead' style='white-space:pre-wrap'>{esc(exc.detail)}</p>"
                f"<a class='btn primary' href='/'>Back to upload</a></div>")
        return HTMLResponse(shell("Error", body), status_code=exc.status_code)

    # home
    @app.get("/", response_class=HTMLResponse)
    def home():
        """Show the upload form, category choices, and recent runs."""
        cats = "".join(
            f"<div class='cat'><input type='radio' name='category' id='c_{k}' value='{k}'{' checked' if k == 'default' else ''}>"
            f"<label for='c_{k}'><b>{t}</b><span>{d}</span></label></div>" for k, t, d in CATEGORIES)
        recent = store.list_runs(5)
        if recent:
            rows = ""
            for r in recent:
                run = store.get_run(r[0])
                rows += (f"<tr><td><a href='/run/{r[0]}'><b>{esc(r[1])}</b></a></td><td>{esc(r[2])}</td>"
                         f"<td>{status_pill(run)}</td><td style='color:var(--muted)'>{_fmt_time(r[3])}</td></tr>")
            recent_html = (f"<h3>Recent runs</h3><div class='card scroll-x' style='padding:6px'><table><tbody>{rows}</tbody></table></div>")
        else:
            recent_html = ""
        body = f"""
<div class='narrow' style='margin:0 auto'>
<h1>Check a drawing before it goes to manufacturing</h1>
<p class='lead'>Upload a drawing and get a verification report with every finding located on the drawing. You review, you decide.</p>
<form id='f' class='card' action='/check' method='post' enctype='multipart/form-data'>
 <label class='dropzone' id='dz'>
  <input class='vh' type='file' name='file' id='file' accept='{ACCEPT}' required>
  {ICON_UP}
  <div class='dz-title'>Drop your drawing here or <u>browse</u></div>
  <div class='dz-sub'>DXF, DWG, PDF, JPG, PNG, TIFF. Images get OCR and pixel-based geometry candidates; PDFs get text/OCR checks.</div>
  <div class='chosen' id='chosen' hidden></div>
 </label>
  <label class='hint' for='image-kind'>Raster image workflow</label>
  <select id='image-kind' name='image_kind'>
   <option value='drawing'>2D engineering drawing</option>
   <option value='cad_inspection'>3D CAD inspection (separate manual review)</option>
  </select>
 <h3>Part category</h3><div class='cats'>{cats}</div>
 <label class='switch-row'><input type='checkbox' name='use_history' checked>
  <div><b>Compare with approved drawings</b><small>Flags values that differ from similar approved parts (DXF only)</small></div></label>
 <button class='btn primary big' type='submit'>Run verification</button>
</form>
<div class='grid3'>
 <div class='card feat'><div class='ic'>&#128203;</div><b>Rule checks</b><span>Material, revision, units, tolerances, surface finish, threads.</span></div>
 <div class='card feat'><div class='ic'>&#128208;</div><b>Geometry checks</b><span>Missing hole specs, wrong dimension values, duplicates, edge distance.</span></div>
 <div class='card feat'><div class='ic'>&#128218;</div><b>History comparison</b><span>Compares against your approved drawings. Never auto-corrects.</span></div>
</div>
{recent_html}
</div>
<div class='busy' id='busy'><div class='box'><div class='spin'></div><b>Analysing drawing...</b>
<div class='hint'>Images and scanned PDFs use OCR and can take up to a minute.</div></div></div>"""
        return page("Drawing Checker", body, "verify", HOME_JS)

    @app.post("/check")
    async def check(
        file: UploadFile = File(...),
        category: str = Form("default"),
        use_history: str = Form(None),
        image_kind: str = Form("drawing"),
    ):
        """Save an uploaded drawing, verify it, persist the run, and redirect."""
        ext = os.path.splitext(file.filename)[1].lower()
        if ext not in SUPPORTED:
            raise HTTPException(400, f"Unsupported file type '{ext}'.\nSupported: {', '.join(SUPPORTED)}")
        if image_kind not in IMAGE_KINDS:
            raise HTTPException(400, f"Unknown image workflow '{image_kind}'.")
        # Keep uploads inside the application upload folder by using only the
        # client filename's basename.
        path = os.path.join(up_dir, os.path.basename(file.filename))
        with open(path, "wb") as fh:
            shutil.copyfileobj(file.file, fh)
        try:
            with collect_check_outcomes() as outcome_collector:
                data, findings, n = verify(
                    path,
                    category,
                    cfg,
                    hist_path if use_history else None,
                    image_kind=image_kind,
                )
        except Exception as e:
            raise HTTPException(400, str(e))
        store.apply_remembered(file.filename, findings)
        source = path
        if data.source == "dxf" and data.dxf_path and data.dxf_path != path:      # DWG: keep the converted DXF
            source = os.path.join(up_dir, os.path.basename(data.dxf_path))
            shutil.copy2(data.dxf_path, source)
        run_id = store.save_run(
            file.filename, category, findings, source, image_kind=image_kind
        )
        outcomes = outcome_collector.build(data, findings, cfg, category)
        save_check_outcomes(data_dir, run_id, outcomes)
        return RedirectResponse(f"/run/{run_id}", status_code=303)

    def _render(run_id):
        """Rebuild the report page from a stored run and its retained source file."""
        run = store.get_run(run_id)
        if not run:
            raise HTTPException(404, "Run not found")
        fs = [Finding(**{k: v for k, v in d.items() if k != "location"},
                      location=tuple(d["location"]) if d["location"] else None) for d in run["findings"]]
        src = run["source"]
        if not os.path.isfile(src):
            raise HTTPException(410, "The source file for this run is no longer available.")
        data = load_drawing(
            src, cfg, image_kind=run.get("image_kind", "drawing")
        )
        data.path = run["filename"]
        return build_html(
            data,
            fs,
            0,
            run["category"],
            run_id=run_id,
            signoff=run["signoff"],
            check_outcomes=load_check_outcomes(data_dir, run_id),
        )

    @app.get("/run/{run_id}", response_class=HTMLResponse)
    def run_page(run_id: int):
        """Display a single interactive run report."""
        return HTMLResponse(_render(run_id))

    @app.get("/api/run/{run_id}")
    def run_json(run_id: int):
        """Return stored run metadata and findings without exposing its file path."""
        run = store.get_run(run_id)
        if not run:
            raise HTTPException(404, "Run not found")
        run["check_outcomes"] = load_check_outcomes(data_dir, run_id)
        run.pop("source", None)
        return run
    
    @app.post("/api/run/{run_id}/finding/{finding_ref}")
    async def set_status(run_id: int, finding_ref: str, request: Request):
        """Persist a finding status using its index or stable ID."""
        body = await request.json()

        run = store.get_run(run_id)
        if not run:
            raise HTTPException(404, "Run not found")

        try:
            # Resolve legacy numeric index or stable finding ID.
            if finding_ref.isdigit():
                idx = int(finding_ref)
                if idx < 0 or idx >= len(run["findings"]):
                    raise IndexError(
                        f"Finding index {idx} is out of range."
                    )
                finding = run["findings"][idx]
            else:
                matches = [
                    f for f in run["findings"]
                    if f.get("finding_id") == finding_ref
                ]
                if not matches:
                    raise ValueError(
                        f"Finding ID '{finding_ref}' was not found."
                    )
                finding = matches[0]

            selector = (
                int(finding_ref)
                if finding_ref.isdigit()
                else finding_ref
            )

            store.update_finding(
                run_id,
                selector,
                body.get("status", "open"),
                body.get("note", ""),
            )

            updated_run = store.get_run(run_id)
            f = next(
                item for item in updated_run["findings"]
                if item["finding_id"] == finding["finding_id"]
            )

            fo = Finding(
                f["severity"],
                f["code"],
                f["title"],
                f["message"],
                tuple(f["location"]) if f["location"] else None,
                f["evidence"],
                f["status"],
                f["note"],
                finding_id=f["finding_id"],
            )

            if fo.status == "not_applicable":
                store.remember(updated_run["filename"], fo)

        except (ValueError, IndexError) as e:
            raise HTTPException(400, str(e))

        return {"ok": True, "finding": f}
    
    @app.post("/api/run/{run_id}/signoff")
    async def signoff(run_id: int, request: Request):
        """Record sign-off only after source validation and review checks."""
        run = store.get_run(run_id)

        if not run:
            return JSONResponse(
                {"detail": "Run not found."},
                status_code=404,
            )

        if run.get("image_kind") == "cad_inspection":
            return JSONResponse(
                {
                    "detail": (
                        "CAD inspection images require their dedicated manual review "
                        "workflow; 2D drawing sign-off is not available."
                    )
                },
                status_code=409,
            )

        source = run.get("source")

        # The original file must be available for fresh validation.
        if not source or not os.path.isfile(source):
            return JSONResponse(
                {"detail": "Original source file is unavailable. Sign-off cannot be verified."},
                status_code=409,
            )

        try:
            data = load_drawing(
                source, cfg, image_kind=run.get("image_kind", "drawing")
            )
        except Exception:
            return JSONResponse(
                {"detail": "Source file could not be revalidated. Sign-off is blocked."},
                status_code=409,
            )

        # Raster images require confirmed automated screening.
        if data.source == "image":
            validation_status = "not_checked"

            for note in data.notes:
                if note.startswith("Image validation:"):
                    validation_status = (
                        note.split(":", 1)[1].strip().split()[0]
                    )
                    break

            if validation_status != "likely_drawing":
                return JSONResponse(
                    {
                        "detail": (
                            "Image validation is not confirmed. "
                            "Manual review is required before sign-off."
                        )
                    },
                    status_code=409,
                )

        body = await request.json()

        try:
            store.sign_off(run_id, body.get("engineer", ""))
        except ValueError as e:
            return JSONResponse({"detail": str(e)}, status_code=400)

        return {"ok": True}


    # runs
    @app.get("/runs", response_class=HTMLResponse)
    def runs():
        rows = ""

        for r in store.list_runs():
            rows += f"""
            <tr>
                <td><a href="/run/{r[0]}">#{r[0]}</a></td>
                <td>{html.escape(r[1])}</td>
                <td>{html.escape(r[2])}</td>
                <td>{html.escape(r[5] or 'drawing')}</td>
                <td>{html.escape(r[4] or 'pending')}</td>
                <td>
                    <form action="/runs/{r[0]}/delete" method="post"
                          onsubmit="return confirm('Delete this run?')">
                        <button type="submit">Delete</button>
                    </form>
                </td>
            </tr>
            """

        body = f"""
        <div class="card">
            <h2>Recent Runs</h2>
            <table>
                <thead>
                    <tr>
                        <th>Run</th>
                        <th>File</th>
                        <th>Category</th>
                        <th>Image workflow</th>
                        <th>Sign-off</th>
                        <th>Action</th>
                    </tr>
                </thead>
                <tbody>
                    {rows}
                </tbody>
            </table>
        </div>
        """

        return page("Recent Runs", body, active="runs")

    @app.post("/runs/{run_id}/delete")
    def delete_run(run_id: int):

        run = store.get_run(run_id)

        if not run:
            raise HTTPException(404, "Run not found")

        source = store.delete_run(run_id)
        delete_check_outcomes(data_dir, run_id)

        # Delete the uploaded file only if no other run uses it.
        if source:
            source_path = os.path.abspath(source)
            upload_path = os.path.abspath(up_dir)

            if os.path.commonpath([upload_path, source_path]) == upload_path:
                still_used = store.con.execute(
                    "SELECT 1 FROM runs WHERE source=? LIMIT 1",
                    (source,)
                ).fetchone()

                if not still_used and os.path.isfile(source_path):
                    os.remove(source_path)

        return RedirectResponse("/runs", status_code=303)

    # approved history   
    @app.get("/history", response_class=HTMLResponse)
    def history():
        """Show and manage approved drawing references."""
        db = HistoryDB(hist_path)

        drawings = db.con.execute(
            "SELECT id, category FROM drawings WHERE approved=1 ORDER BY id"
        ).fetchall()

        category_labels = {k: t for k, t, _ in CATEGORIES}
        category_counts = {k: 0 for k, _, _ in CATEGORIES}

        for drawing_id, category in drawings:
            if category in category_counts:
                category_counts[category] += 1

        total_drawings = len(drawings)
        total_categories = sum(
            1 for count in category_counts.values() if count > 0
        )

        cat_opts = "".join(
            f"<option value='{esc(k)}'>{esc(t)}</option>"
            for k, t, _ in CATEGORIES
        )

        cards = ""

        for drawing_id, category in drawings:
            safe_id = esc(drawing_id)
            safe_category = esc(category)
            category_name = esc(category_labels.get(category, category))

            cards += f"""
            <div class="card approved-card"
                 data-search="{esc(drawing_id.lower())}"
                 data-category="{safe_category}"
                 style="padding:18px">

                <div style="display:flex;justify-content:space-between;
                            align-items:center;gap:10px;flex-wrap:wrap">

                    <span class="pill ok">✓ Approved</span>
                    <span class="pill">{category_name}</span>
                </div>

                <h3 style="margin:18px 0 5px;overflow-wrap:anywhere">
                    {safe_id}
                </h3>

                <p class="hint" style="margin:0 0 18px">
                    Approved reference drawing
                </p>

                <div style="display:flex;justify-content:flex-end;
                            border-top:1px solid var(--line);padding-top:12px">

                    <form action="/history/delete" method="post"
                          onsubmit="return confirm('Delete this approved drawing?')">

                        <input type="hidden" name="drawing_id"
                               value="{safe_id}">

                        <button class="btn sm" type="submit">
                            Delete
                        </button>
                    </form>
                </div>
            </div>
            """

        if cards:
            library_content = f"""
            <div id="approved-grid"
                 style="display:grid;
                        grid-template-columns:repeat(auto-fill,minmax(230px,1fr));
                        gap:14px">
                {cards}
            </div>

            <div id="no-results" class="card empty" hidden>
                <h3>No matching drawings found</h3>
                <p>Try another Drawing ID or category.</p>
            </div>
            """
        else:
            library_content = """
            <div class="card empty">
                <h2>Your library is empty</h2>
                <p>Add reviewed and released DXF drawings to create
                   your approved reference library.</p>
                <p class="hint">
                    History comparison requires at least 3 similar
                    approved drawings.
                </p>
            </div>
            """

        category_summary = "".join(
            f"""
            <span class="pill" style="margin:3px">
                {esc(category_labels[k])}: {count}
            </span>
            """
            for k, count in category_counts.items()
            if count > 0
        )

        body = f"""
        <h1>Approved Drawing Library</h1>

        <p class="lead">
            Manage trusted engineering drawings used as references
            for future drawing comparisons.
        </p>

        <div class="stats">
            <div class="card">
                <div class="hint">Total drawings</div>
                <h2>{total_drawings}</h2>
            </div>

            <div class="card">
                <div class="hint">Categories used</div>
                <h2>{total_categories}</h2>
            </div>

            <div class="card">
                <div class="hint">Approved references</div>
                <h2>{total_drawings}</h2>
            </div>
        </div>

        <form class="card" action="/history/add" method="post"
              enctype="multipart/form-data">

            <h2>Add an approved drawing</h2>

            <p class="hint">
                Only upload drawings that have been reviewed and released.
            </p>

            <div style="display:grid;
                        grid-template-columns:2fr 1.2fr 1fr;
                        gap:14px;align-items:end" class="hform">

                <div>
                    <label class="hint">DXF file</label>
                    <input type="file" name="file" accept=".dxf" required>
                </div>

                <div>
                    <label class="hint">Drawing ID</label>
                    <input type="text" name="drawing_id"
                           placeholder="e.g. BRK-001" required>
                </div>

                <div>
                    <label class="hint">Category</label>
                    <select name="category" required>
                        {cat_opts}
                    </select>
                </div>
            </div>

            <button class="btn primary" style="margin-top:16px" type="submit">
                + Add approved drawing
            </button>
        </form>

        <div style="margin:26px 0 14px">
            <h2 style="margin-bottom:5px">
                Drawing Library ({total_drawings})
            </h2>
            <p class="hint">
                Search, filter and manage your approved references.
            </p>
            {category_summary}
        </div>

        <div style="display:grid;
                    grid-template-columns:2fr 1fr;
                    gap:12px;margin-bottom:16px">

            <input type="text" id="drawing-search"
                   placeholder="Search by Drawing ID..."
                   oninput="filterApproved()">

            <select id="category-filter" onchange="filterApproved()">
                <option value="">All categories</option>
                {cat_opts}
            </select>
        </div>

        <p class="hint" id="result-count">
            Showing {total_drawings} drawings
        </p>

        {library_content}
        """

        script = """
        function filterApproved() {
            const search = document
                .getElementById('drawing-search')
                .value.toLowerCase().trim();

            const category = document
                .getElementById('category-filter').value;

            const cards = document.querySelectorAll('.approved-card');
            const noResults = document.getElementById('no-results');
            const resultCount = document.getElementById('result-count');

            let visible = 0;

            cards.forEach(card => {
                const matchesSearch =
                    card.dataset.search.includes(search);

                const matchesCategory =
                    !category || card.dataset.category === category;

                const show = matchesSearch && matchesCategory;

                card.style.display = show ? '' : 'none';

                if (show) visible++;
            });

            if (noResults) {
                noResults.hidden = visible !== 0;
            }

            if (resultCount) {
                resultCount.textContent =
                    'Showing ' + visible + ' of ' + cards.length +
                    ' drawings';
            }
        }
        """

        return page("Approved drawings", body, "history", script)

    @app.post("/history/add")
    async def history_add(
        file: UploadFile = File(...),
        drawing_id: str = Form(...),
        category: str = Form(...)
    ):
        """Validate and add a reviewed DXF to approved history."""

        drawing_id = drawing_id.strip()
        category = category.strip()

        if not drawing_id:
            raise HTTPException(400, "Drawing ID is required.")

        valid_categories = {k for k, _, _ in CATEGORIES}

        if category not in valid_categories:
            raise HTTPException(400, "Invalid drawing category.")

        if os.path.splitext(file.filename or "")[1].lower() != ".dxf":
            raise HTTPException(400, "Only DXF files are accepted.")

        db = HistoryDB(hist_path)

        existing = db.con.execute(
            "SELECT 1 FROM drawings WHERE id=?",
            (drawing_id,)
        ).fetchone()

        if existing:
            raise HTTPException(
                409,
                f"Drawing ID '{drawing_id}' already exists. Use a different ID."
            )

        with tempfile.NamedTemporaryFile(suffix=".dxf", delete=False) as t:
            temp_path = t.name
            shutil.copyfileobj(file.file, t)

        try:
            data = extract(temp_path, cfg["outline_layers"])
            db.add(drawing_id, category, data, cfg=cfg)

        except Exception as e:
            raise HTTPException(400, f"Could not read DXF: {e}")

        finally:
            if os.path.exists(temp_path):
                os.unlink(temp_path)

        return RedirectResponse("/history", status_code=303)

    @app.post("/history/delete")
    def history_delete(drawing_id: str = Form(...)):
        """Delete an approved drawing reference."""
        db = HistoryDB(hist_path)

        db.con.execute(
            "DELETE FROM drawings WHERE id=? AND approved=1",
            (drawing_id,)
        )
        db.con.commit()

        return RedirectResponse("/history", status_code=303)


    return app


def serve(host="127.0.0.1", port=8000):
    """Start the local FastAPI application with Uvicorn."""
    import uvicorn
    print(f"Open http://{host}:{port} in your browser")
    uvicorn.run(create_app(), host=host, port=port)