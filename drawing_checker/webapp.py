"""Local FastAPI application for drawing verification and review."""
import os, shutil, tempfile
from datetime import datetime
from fastapi import FastAPI, File, Form, UploadFile, HTTPException, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse
from .engine import load_config, verify, load_drawing, SUPPORTED
from .history import HistoryDB
from .extractor import extract
from .models import Finding
from .report import build_html
from .review import ReviewStore
from .ui import shell, esc

DATA_DIR = os.environ.get("DC_DATA_DIR", "data")
ACCEPT = ".dxf,.dwg,.pdf,.jpg,.jpeg,.png,.tif,.tiff,.bmp"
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
    cfg = load_config()
    store = ReviewStore(os.path.join(data_dir, "reviews.db"))
    hist_path = os.path.join(data_dir, "history.db")
    up_dir = os.path.join(data_dir, "uploads"); os.makedirs(up_dir, exist_ok=True)

    def page(title, body, active="", script=""):
        """Render a web page using the shared UI shell."""
        return HTMLResponse(shell(title, body, active=active, script=script))

    def run_summary(run):
        """Count open ERROR and WARNING findings for a stored run."""
        fs = run["findings"]
        e = sum(f["severity"] == "ERROR" and f["status"] == "open" for f in fs)
        w = sum(f["severity"] == "WARNING" and f["status"] == "open" for f in fs)
        return e, w

    def status_pill(run):
        """Return the HTML status badge shown in run lists."""
        if run["signoff"]:
            return f"<span class='pill ok'>Signed: {esc(run['signoff'])}</span>"
        e, _ = run_summary(run)
        return f"<span class='pill err'>{e} open error{'s' if e != 1 else ''}</span>" if e else "<span class='pill warn'>Review pending</span>"

    # ---------- errors: friendly page for browsers, JSON for the API
    @app.exception_handler(HTTPException)
    async def http_error(request: Request, exc: HTTPException):
        """Return API JSON errors or a readable browser error page."""
        if request.url.path.startswith("/api"):
            return JSONResponse({"detail": exc.detail}, status_code=exc.status_code)
        body = (f"<div class='card errbox'><div class='big'>&#9888;&#65039;</div><h1>Something went wrong</h1>"
                f"<p class='lead' style='white-space:pre-wrap'>{esc(exc.detail)}</p>"
                f"<a class='btn primary' href='/'>Back to upload</a></div>")
        return HTMLResponse(shell("Error", body), status_code=exc.status_code)

    # ---------- home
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
    async def check(file: UploadFile = File(...), category: str = Form("default"), use_history: str = Form(None)):
        """Save an uploaded drawing, verify it, persist the run, and redirect."""
        ext = os.path.splitext(file.filename)[1].lower()
        if ext not in SUPPORTED:
            raise HTTPException(400, f"Unsupported file type '{ext}'.\nSupported: {', '.join(SUPPORTED)}")
        # Keep uploads inside the application upload folder by using only the
        # client filename's basename.
        path = os.path.join(up_dir, os.path.basename(file.filename))
        with open(path, "wb") as fh:
            shutil.copyfileobj(file.file, fh)
        try:
            data, findings, n = verify(path, category, cfg, hist_path if use_history else None)
        except Exception as e:
            raise HTTPException(400, str(e))
        store.apply_remembered(file.filename, findings)
        source = path
        if data.source == "dxf" and data.dxf_path and data.dxf_path != path:      # DWG: keep the converted DXF
            source = os.path.join(up_dir, os.path.basename(data.dxf_path))
            shutil.copy2(data.dxf_path, source)
        run_id = store.save_run(file.filename, category, findings, source)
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
        data = load_drawing(src, cfg)
        data.path = run["filename"]
        return build_html(data, fs, 0, run["category"], run_id=run_id, signoff=run["signoff"])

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
        run.pop("source", None)
        return run

    @app.post("/api/run/{run_id}/finding/{idx}")
    async def set_status(run_id: int, idx: int, request: Request):
        """Persist a finding status and optional correction note from the report."""
        body = await request.json()
        try:
            store.update_finding(run_id, idx, body.get("status", "open"), body.get("note", ""))
            run = store.get_run(run_id)
            f = run["findings"][idx]
            fo = Finding(f["severity"], f["code"], f["title"], f["message"],
                         tuple(f["location"]) if f["location"] else None, f["evidence"], f["status"], f["note"])
            if fo.status == "not_applicable":     # remember for the next revision of this drawing
                store.remember(run["filename"], fo)
        except (ValueError, IndexError) as e:
            raise HTTPException(400, str(e))
        return {"ok": True}

    @app.post("/api/run/{run_id}/signoff")
    async def signoff(run_id: int, request: Request):
        """Record engineer sign-off after the review store checks open errors."""
        body = await request.json()
        try:
            store.sign_off(run_id, body.get("engineer", ""))
        except ValueError as e:
            return JSONResponse({"detail": str(e)}, status_code=400)
        return {"ok": True}

    # ---------- runs
    @app.get("/runs", response_class=HTMLResponse)
    def runs():
        """List recent verification runs and their review status."""
        rows = ""
        for r in store.list_runs():
            run = store.get_run(r[0]); e, w = run_summary(run)
            rows += (f"<tr><td><a href='/run/{r[0]}'><b>{esc(r[1])}</b></a></td><td><span class='pill'>{esc(r[2])}</span></td>"
                     f"<td><span class='pill err'>{e}</span> <span class='pill warn'>{w}</span></td><td>{status_pill(run)}</td>"
                     f"<td style='color:var(--muted)'>{_fmt_time(r[3])}</td><td><a class='btn sm' href='/run/{r[0]}'>Open</a></td></tr>")
        table = (f"<div class='card scroll-x' style='padding:6px'><table><thead><tr><th>Drawing</th><th>Category</th>"
                 f"<th>Open errors / warnings</th><th>Status</th><th>Checked</th><th></th></tr></thead><tbody>{rows}</tbody></table></div>"
                 if rows else "<div class='card empty'>No runs yet. <a href='/'>Verify your first drawing</a>.</div>")
        return page("Runs", f"<h1>Runs</h1><p class='lead'>Every verification and its review status.</p>{table}", "runs")

    # ---------- approved history
    @app.get("/history", response_class=HTMLResponse)
    def history():
        """Show approved drawing IDs and the DXF upload form."""
        db = HistoryDB(hist_path)
        rows = "".join(f"<tr><td><b>{esc(r[0])}</b></td><td><span class='pill'>{esc(r[1])}</span></td>"
                       f"<td><span class='pill ok'>approved</span></td></tr>"
                       for r in db.con.execute("SELECT id,category FROM drawings WHERE approved=1 ORDER BY id"))
        cat_opts = "".join(f"<option value='{k}'>{t}</option>" for k, t, _ in CATEGORIES)
        table = (f"<div class='card scroll-x' style='padding:6px'><table><thead><tr><th>Drawing ID</th><th>Category</th><th>Status</th>"
                 f"</tr></thead><tbody>{rows}</tbody></table></div>" if rows else
                 "<div class='card empty'>No approved drawings yet. Add some above. The history check needs at least 3 similar ones.</div>")
        body = f"""<h1>Approved drawings</h1>
<p class='lead'>Drawings you trust. New drawings are compared against these. Only add drawings that were reviewed and released.</p>
<form class='card' action='/history/add' method='post' enctype='multipart/form-data'>
 <h2>Add an approved drawing (DXF)</h2>
 <div style='display:grid;grid-template-columns:2fr 1.2fr 1fr;gap:10px;align-items:end' class='hform'>
  <div><label class='hint'>DXF file</label><input type='file' name='file' accept='.dxf' required></div>
  <div><label class='hint'>Drawing ID</label><input name='drawing_id' placeholder='e.g. BRK-001' required></div>
  <div><label class='hint'>Category</label><select name='category'>{cat_opts}</select></div>
 </div><button class='btn primary' style='margin-top:14px'>Add as approved</button></form>
<h3>Library ({len(rows.split('<tr>')) - 1 if rows else 0})</h3>{table}"""
        return page("Approved drawings", body, "history")

    @app.post("/history/add")
    async def history_add(file: UploadFile = File(...), drawing_id: str = Form(...), category: str = Form(...)):
        """Temporarily store, extract, and add an approved DXF to history."""
        with tempfile.NamedTemporaryFile(suffix=".dxf", delete=False) as t:
            shutil.copyfileobj(file.file, t)
        try:
            HistoryDB(hist_path).add(drawing_id, category, extract(t.name, cfg["outline_layers"]))
        except Exception as e:
            raise HTTPException(400, f"Could not read DXF: {e}")
        finally:
            os.unlink(t.name)
        return RedirectResponse("/history", status_code=303)

    return app


def serve(host="127.0.0.1", port=8000):
    """Start the local FastAPI application with Uvicorn."""
    import uvicorn
    print(f"Open http://{host}:{port} in your browser")
    uvicorn.run(create_app(), host=host, port=port)