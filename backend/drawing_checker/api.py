"""JSON API (FastAPI) for the React frontend.

Run ``python -m drawing_checker web``: if ``frontend/dist`` exists (built with ``npm run build``)
the React app and this API are served together on one port; otherwise the original
server-rendered pages (``webapp.py``) are used. The engine, review store and history database are
the same ones used by the CLI, desktop app and classic web pages.
"""
import uuid
import json
import time
import threading
import math
import os
import shutil
import tempfile
from pathlib import Path
from typing import Optional
from pydantic import BaseModel

from fastapi import FastAPI, File, Form, HTTPException, Request, UploadFile, Depends
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles

from .auth import AuthStore, SESSION_COOKIE, SESSION_LIFETIME
from . import __version__
from .ai.dimension_parser import REVIEW_CONFIDENCE
from .check_outcomes import collect_check_outcomes
from .engine import SUPPORTED, load_config, verify
from .extractor import extract
from .history import ApprovedDrawingExists, HistoryDB
from .models import Finding
from .evaluation import acceptance_stats
from .report import build_preview
from .report_pdf import build_pdf
from .review import STATUSES, ReviewStore

DATA_DIR = os.environ.get("DC_DATA_DIR", "data")
DIST = Path(os.environ.get("DC_FRONTEND_DIST") or Path(__file__).resolve().parent.parent.parent / "frontend" / "dist")
MAX_UPLOAD_MB = 100
IMAGE_KINDS = ("drawing", "cad_inspection")
CATEGORIES = [
    {"id": "bracket", "label": "Bracket", "desc": "Brackets, mounts, clips"},
    {"id": "plate", "label": "Plate", "desc": "Plates, covers, panels"},
    {"id": "shaft", "label": "Shaft", "desc": "Shafts, pins, spindles"},
    {"id": "gear", "label": "Gear", "desc": "Gears, splines, sprockets"},
    {"id": "frame", "label": "Frame", "desc": "Frames and structures"},
    {"id": "default", "label": "General", "desc": "Any other part"},
]
CATEGORY_IDS = {c["id"] for c in CATEGORIES}


def validation_of(data):
    """Return (status, message) from the image-validation note; ``not_checked`` for other sources."""
    for note in data.notes:
        if note.startswith("Image validation:"):
            body = note.split(":", 1)[1].strip().replace("..", ".")
            return body.split()[0], body
    return "not_checked", ""


def counts(findings):
    """Open-finding counters shown in lists and run headers."""
    def open_of(severity):
        return sum(f["severity"] == severity and f["status"] == "open" for f in findings)
    return {"errors": open_of("ERROR"), "warnings": open_of("WARNING"), "suggestions": open_of("SUGGESTION"),
            "total": len(findings), "resolved": sum(f["status"] != "open" for f in findings)}


def image_overlay(data, findings):
    """Boxes and tables the React viewer draws on top of a raster preview."""
    markers = []
    locations = []
    for index, finding in enumerate(findings):
        if data.source == "pdf":
            page_number = finding.page_number
            page_size = (
                data.page_sizes[page_number - 1]
                if page_number is not None
                and 1 <= page_number <= len(data.page_sizes)
                else (None, None)
            )
            width, height = page_size
        else:
            page_number = None
            width, height = data.image_size or (None, None)
        if (
            finding.location
            and width is not None
            and height is not None
            and all(math.isfinite(float(value)) for value in finding.location)
            and 0 <= finding.location[0] <= width
            and 0 <= finding.location[1] <= height
        ):
            location_marker = {
                "finding": index,
                "x": finding.location[0],
                "y": finding.location[1],
                "severity": finding.severity,
            }
            if data.source == "pdf":
                location_marker["page_number"] = page_number
            locations.append(location_marker)
        issue = finding.issue_id or ""
        kind, _, number = issue.partition("-")
        if not number.isdigit():
            continue
        position = int(number) - 1
        if kind in ("AI001", "AI003") and 0 <= position < len(data.dimension_predictions):
            prediction = data.dimension_predictions[position]
            low = (
                prediction.needs_review
                or prediction.confidence is None
                or prediction.confidence < REVIEW_CONFIDENCE
            )
            marker = {
                "finding": index,
                "bbox": prediction.bbox,
                "kind": "dimension",
                "low": low,
            }
            if data.source == "pdf":
                marker["page_number"] = prediction.page_number
            markers.append(marker)
        elif kind == "AI002" and 0 <= position < len(data.symbol_predictions):
            markers.append({"finding": index, "bbox": data.symbol_predictions[position]["bbox"],
                            "kind": "symbol", "low": False})
    geometry = data.image_geometry or {}
    return {
        "width": (
            data.page_sizes[0][0]
            if data.source == "pdf" and data.page_sizes
            else data.image_size[0] if data.image_size else None
        ),
        "height": (
            data.page_sizes[0][1]
            if data.source == "pdf" and data.page_sizes
            else data.image_size[1] if data.image_size else None
        ),
        "markers": [m for m in markers if m["bbox"]],
        "locations": locations,
        "highlight_paths": [
            {
                "finding": index,
                "code": finding.code,
                "severity": finding.severity,
                "paths": finding.highlight_geometry,
                **(
                    {"page_number": finding.page_number}
                    if data.source == "pdf" else {}
                ),
            }
            for index, finding in enumerate(findings)
            if finding.highlight_geometry
        ],
        "ocr_text": [
            {
                "text": t.text,
                "confidence": t.confidence,
                "page_number": t.page_number,
            }
            for t in data.texts
        ],
        "datum_references": [
            reference.to_dict() for reference in data.datum_references
        ],
        "dimensions": [{
            "value": d.value,
            "value_text": d.value_text,
            "unit": d.unit,
            "type": d.dtype,
            "confidence": d.confidence,
            "raw": d.raw_text,
            "tolerance": d.tolerance,
            "tolerance_upper": d.tolerance_upper,
            "tolerance_lower": d.tolerance_lower,
            "quantity": d.quantity,
            "page_number": d.page_number,
            "needs_review": d.needs_review,
            "review_required": (
                d.needs_review
                or d.confidence is None
                or d.confidence < REVIEW_CONFIDENCE
            ),
        } for d in data.dimension_predictions],
        "geometry": {k: len(geometry.get(k, [])) for k in
                     ("lines", "circles", "arcs", "polygons", "slots", "symmetry_candidates")} if geometry else {},
        "page_count": data.page_count,
        "page_sizes": [
            {"page_number": index + 1, "width": size[0], "height": size[1]}
            for index, size in enumerate(data.page_sizes)
        ],
    }


def create_api_app(data_dir=DATA_DIR, dist=None):
    """Build the FastAPI application (API routes first, then the React single-page app)."""
    os.makedirs(data_dir, exist_ok=True)
    dist = Path(dist) if dist else DIST
    app = FastAPI(title="Drawing Checker API", version=__version__)
    @app.middleware("http")
    async def verify_request_origin(request: Request, call_next):
        if request.method in {"POST", "PUT", "PATCH", "DELETE"}:
            origin = request.headers.get("origin")

            if origin:
                expected_origin = (
                    f"{request.url.scheme}://{request.headers.get('host', '')}"
                )

                if origin.rstrip("/") != expected_origin.rstrip("/"):
                    return JSONResponse(
                        status_code=403,
                        content={"detail": "Request origin is not allowed."},
                    )

        return await call_next(request)
    cfg = load_config()
    store = ReviewStore(os.path.join(data_dir, "reviews.db"))
    auth_store = AuthStore(os.path.join(data_dir, "accounts.db"))
    login_attempts = {}
    login_attempts_lock = threading.Lock()
    login_window = 15 * 60
    login_max_attempts = 5
    login_block_time = 15 * 60
    def require_user(request: Request):
        account = auth_store.get_session_account(
            request.cookies.get(SESSION_COOKIE)
        )
        if not account:
            raise HTTPException(401, "Please log in to continue.")
        return account

    def require_admin(account=Depends(require_user)):
        if account.get("role") != "admin":
            raise HTTPException(403, "Administrator access is required.")
        return account

    hist_path = os.path.join(data_dir, "history.db")
    up_dir = os.path.join(data_dir, "uploads")
    pv_dir = os.path.join(data_dir, "previews")
    os.makedirs(up_dir, exist_ok=True)
    os.makedirs(pv_dir, exist_ok=True)

    class FindingStatusRequest(BaseModel):
        status: str = "open"
        note: str = ""
        reviewer: str = ""
    class SignupRequest(BaseModel):
        name: str
        email: str
        password: str

    class LoginRequest(BaseModel):
        email: str
        password: str

    @app.post("/api/auth/signup")
    def signup(body: SignupRequest, response: Response, request: Request):
        try:
            account = auth_store.create_account(
                body.name, body.email, body.password
            )
        except ValueError as exc:
            raise HTTPException(400, str(exc))

        token, expires = auth_store.create_session(account["id"])
        response.set_cookie(
            key=SESSION_COOKIE,
            value=token,
            httponly=True,
            secure=request.url.scheme == "https",
            samesite="lax",
            max_age=SESSION_LIFETIME,
            path="/",
        )
        return {"account": account}

    @app.post("/api/auth/login")
    def login(body: LoginRequest, response: Response, request: Request):
        client_key = request.client.host if request.client else "unknown"
        now = time.time()

        with login_attempts_lock:
            attempts = login_attempts.get(client_key, [])
            attempts = [
                item for item in attempts
                if now - item < login_window
            ]

            if len(attempts) >= login_max_attempts:
                login_attempts[client_key] = attempts
                raise HTTPException(
                    429,
                    "Too many login attempts. Please try again later.",
                )

        account = auth_store.authenticate(body.email, body.password)

        if not account:
            with login_attempts_lock:
                attempts.append(now)
                login_attempts[client_key] = attempts
            raise HTTPException(401, "Email or password is incorrect.")

        with login_attempts_lock:
            login_attempts.pop(client_key, None)

        token, expires = auth_store.create_session(account["id"])
        response.set_cookie(
            key=SESSION_COOKIE,
            value=token,
            httponly=True,
            secure=request.url.scheme == "https",
            samesite="lax",
            max_age=SESSION_LIFETIME,
            path="/",
        )
        return {"account": account}

    @app.post("/api/auth/logout")
    def logout(request: Request, response: Response):
        auth_store.delete_session(request.cookies.get(SESSION_COOKIE))
        response.delete_cookie(
            key=SESSION_COOKIE,
            path="/",
            httponly=True,
            samesite="lax",
        )
        return {"ok": True}

    @app.get("/api/auth/me")
    def current_account(request: Request):
        account = auth_store.get_session_account(
            request.cookies.get(SESSION_COOKIE)
        )
        if not account:
            raise HTTPException(401, "Not logged in.")
        return {"account": account}

    def account_upload_dir(user_id):
        path = Path(up_dir) / str(user_id)
        path.mkdir(parents=True, exist_ok=True)
        return path

    def account_preview_dir(user_id):
        path = Path(pv_dir) / str(user_id)
        path.mkdir(parents=True, exist_ok=True)
        return path

    def cache_path(run_id, user_id):
        return account_preview_dir(user_id) / f"{run_id}.json"

    @app.get("/api/meta")
    def meta():
        """Static choices for the upload form."""
        return {"version": __version__, "categories": CATEGORIES, "accept": list(SUPPORTED),
                "statuses": list(STATUSES), "max_upload_mb": MAX_UPLOAD_MB,
                "image_kinds": list(IMAGE_KINDS)}

    @app.post("/api/check")
    async def check(file: UploadFile = File(...), category: str = Form("default"),
                    use_history: bool = Form(True),
                    image_kind: str = Form("drawing"),
                    previous: Optional[UploadFile] = File(None),
                    user=Depends(require_user)):
        """Verify an uploaded drawing and store the run.

        ``previous`` is an optional earlier revision (DXF). When given, what changed between the two
        revisions is added to the findings (REV codes).
        """
        extension = os.path.splitext(file.filename or "")[1].lower()
        if extension not in SUPPORTED:
            raise HTTPException(400, f"Unsupported file type '{extension}'. Supported: {', '.join(SUPPORTED)}")
        if category not in CATEGORY_IDS:
            raise HTTPException(400, f"Unknown category '{category}'.")
        if image_kind not in IMAGE_KINDS:
            raise HTTPException(400, f"Unknown image workflow '{image_kind}'.")
        name = os.path.basename(file.filename or "drawing")
        user_upload_dir = account_upload_dir(user["id"])
        user_preview_dir = account_preview_dir(user["id"])
        stored_name = f"{uuid.uuid4().hex}{extension}"
        path = str(user_upload_dir / stored_name)
        previous_path = None
        if previous is not None and previous.filename:
            if extension != ".dxf" or os.path.splitext(previous.filename)[1].lower() != ".dxf":
                raise HTTPException(400, "Revision comparison needs two DXF files.")
            previous_path = str(
                user_upload_dir / f"previous_{uuid.uuid4().hex}.dxf"
            )
            with open(previous_path, "wb") as handle:
                shutil.copyfileobj(previous.file, handle)
        size = 0
        with open(path, "wb") as handle:
            while chunk := await file.read(1024 * 1024):
                size += len(chunk)
                if size > MAX_UPLOAD_MB * 1024 * 1024:
                    handle.close()
                    os.unlink(path)
                    raise HTTPException(413, f"File is larger than {MAX_UPLOAD_MB} MB.")
                handle.write(chunk)
        try:
            with collect_check_outcomes() as outcome_collector:
                data, findings, n_refs = verify(
                    path,
                    category,
                    cfg,
                    hist_path if use_history else None,
                    image_kind=image_kind,
                    previous=previous_path,
                )
        except Exception as exc:
            raise HTTPException(400, str(exc))
        finally:
            if previous_path and os.path.isfile(previous_path):
                os.remove(previous_path)           # only needed during the comparison
        store.apply_remembered(name, findings, user_id=user["id"])
        source = path
        if data.source == "dxf" and data.dxf_path and data.dxf_path != path:      # DWG: keep converted DXF
            source = str(user_upload_dir / f"{uuid.uuid4().hex}.dxf")
            shutil.copy2(data.dxf_path, source)
        run_id = store.save_run(
            name, category, findings, source,
            image_kind=image_kind,
            user_id=user["id"],
        )
        check_outcomes = outcome_collector.build(data, findings, cfg, category)
        status, message = validation_of(data)
        cache_path(run_id, user["id"]).write_text(json.dumps({
            "preview": build_preview(data, findings),
            "image": image_overlay(data, findings)
            if data.source in ("image", "pdf") else None,
            "title_block": data.title_block, "units": data.units, "source_type": data.source,
            "image_kind": data.image_kind,
            "datum_references": [
                reference.to_dict() for reference in data.datum_references
            ],
            "n_refs": n_refs, "notes": data.notes,
            "history_matches": data.history_matches,
            "validation": {"status": status, "message": message},
            "check_outcomes": check_outcomes,
        }), encoding="utf-8")
        return {"id": run_id, "image_kind": image_kind}

    @app.get("/api/account/dashboard")
    def account_dashboard(user=Depends(require_user)):
        """Return account details and private inspection statistics."""
        recent_runs = []

        for row in store.list_runs(5, user_id=user["id"]):
            run = store.get_run(row[0], user_id=user["id"])
            if not run:
                continue

            run_counts = counts(run["findings"])

            recent_runs.append({
                "id": row[0],
                "filename": row[1],
                "category": row[2],
                "created": row[3],
                "signoff": run["signoff"],
                **run_counts,
            })

        all_runs = store.list_runs(100000, user_id=user["id"])
        total_runs = len(all_runs)

        totals = {
            "errors": 0,
            "warnings": 0,
            "suggestions": 0,
            "total_findings": 0,
            "resolved": 0,
            "open": 0,
        }

        for row in all_runs:
            run = store.get_run(row[0], user_id=user["id"])
            if not run:
                continue

            run_counts = counts(run["findings"])
            totals["errors"] += run_counts["errors"]
            totals["warnings"] += run_counts["warnings"]
            totals["suggestions"] += run_counts["suggestions"]
            totals["total_findings"] += run_counts["total"]
            totals["resolved"] += run_counts["resolved"]
            totals["open"] += run_counts["total"] - run_counts["resolved"]

        return {
            "account": {
                "id": user["id"],
                "name": user["name"],
                "email": user["email"],
                "created": user["created"],
                "role": user["role"],
            },
            "statistics": {
                "total_inspections": total_runs,
                **totals,
            },
            "recent_runs": recent_runs,
        }

    @app.get("/api/runs")
    def runs(user=Depends(require_user)):
        """Recent runs belonging only to the logged-in account."""
        result = []
        for row in store.list_runs(100, user_id=user["id"]):
            run = store.get_run(row[0], user_id=user["id"])
            if not run:
                continue
            result.append({
                "id": row[0],
                "filename": row[1],
                "category": row[2],
                "created": row[3],
                "signoff": run["signoff"],
                "image_kind": run["image_kind"],
                **counts(run["findings"]),
            })
        return result

    @app.get("/api/runs/{run_id}")
    def run_detail(run_id: int, user=Depends(require_user)):
        """Everything the run page needs in one response."""
        run = store.get_run(run_id, user_id=user["id"])
        if not run:
            raise HTTPException(404, "Run not found")
        path = cache_path(run_id, user["id"])
        extra = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {
            "preview": {"type": "none", "content": ""}, "image": None, "title_block": {}, "units": "",
            "source_type": "", "n_refs": 0, "notes": [], "validation": {"status": "not_checked", "message": ""},
            "check_outcomes": None, "history_matches": None}
        extra.setdefault("check_outcomes", None)
        extra.setdefault("history_matches", None)
        return {"id": run["id"], "filename": run["filename"], "category": run["category"],
                "created": run["created"], "signoff": run["signoff"],
                "signed_at": run["signed_at"], "image_kind": run["image_kind"],
                "findings": run["findings"], "counts": counts(run["findings"]), **extra}

    @app.get("/api/runs/{run_id}/pages/{page_number}.png")
    def pdf_page_preview(
        run_id: int,
        page_number: int,
        user=Depends(require_user),
    ):
        """Render one bounded-size PDF page for page-aware finding navigation."""
        run = store.get_run(run_id, user_id=user["id"])
        if not run:
            raise HTTPException(404, "Run not found")
        info_path = cache_path(run_id, user["id"])
        info = json.loads(info_path.read_text(encoding="utf-8")) if info_path.exists() else {}
        if info.get("source_type") != "pdf":
            raise HTTPException(409, "Page previews are available only for PDF runs.")
        if page_number < 1:
            raise HTTPException(404, "PDF page numbers start at 1.")
        source = run.get("source")
        if not source or not os.path.isfile(source):
            raise HTTPException(410, "The source PDF for this run is no longer available.")
        import pymupdf
        from .pdf_input import render_pdf_page

        doc = pymupdf.open(source)
        try:
            if page_number > doc.page_count:
                raise HTTPException(404, "PDF page not found.")
            pixmap, _ = render_pdf_page(
                doc[page_number - 1], dpi=110, max_side=1600
            )
            content = pixmap.tobytes("png")
        finally:
            doc.close()
        return Response(content=content, media_type="image/png")

    @app.delete("/api/runs/{run_id}")
    def delete_run(run_id: int, user=Depends(require_user)):
        """Delete a run and its uploaded file (when no other run uses it)."""
        if not store.get_run(run_id, user_id=user["id"]):
            raise HTTPException(404, "Run not found")

        source = store.delete_run(run_id, user_id=user["id"])
        cache_path(run_id, user["id"]).unlink(missing_ok=True)
        if source:
            source_path = os.path.abspath(source)
            upload_root = os.path.abspath(account_upload_dir(user["id"]))

            if os.path.commonpath([upload_root, source_path]) == upload_root:
                still_used = store.con.execute(
                    "SELECT 1 FROM runs WHERE source=? AND user_id=? LIMIT 1",
                    (source, user["id"]),
                ).fetchone()

                if not still_used and os.path.isfile(source_path):
                    os.remove(source_path)
        return {"ok": True}

    @app.post("/api/runs/{run_id}/confirm-drawing")
    async def confirm_drawing(
        run_id: int,
        request: Request,
        user=Depends(require_user),
    ):
        """An engineer states that a held-back image IS a 2D drawing; re-run the full analysis.

        The automatic screening gate stays the default. This is an explicit, named override that is
        recorded in the run (IMG002 finding + validation note). Previous review decisions are reset,
        because the new findings are a different set.
        """
        body = await request.json()
        engineer = (body.get("engineer") or "").strip()
        run = store.get_run(run_id, user_id=user["id"])
        if not run:
            raise HTTPException(404, "Run not found")
        if not engineer:
            raise HTTPException(400, "Your name is required to confirm an image as a drawing.")
        if run["image_kind"] != "drawing":
            raise HTTPException(409, "Only the 2D drawing workflow can be confirmed manually.")
        if run["signoff"]:
            raise HTTPException(409, "This run is already signed off.")
        path = cache_path(run_id, user["id"])
        info = json.loads(path.read_text(encoding="utf-8")) if path.exists() else None
        if info is None or info.get("source_type") != "image":
            raise HTTPException(409, "Only image runs can be confirmed manually.")
        if info["validation"]["status"] == "likely_drawing":
            raise HTTPException(409, "This image is already confirmed as a drawing.")
        if info["validation"]["status"] == "not_engineering":
            raise HTTPException(409, "The local classifier is confident this is not an engineering drawing, "
                                     "so manual confirmation is not offered.")
        if not os.path.isfile(run["source"]):
            raise HTTPException(410, "The source file for this run is no longer available.")
        try:
            with collect_check_outcomes() as outcome_collector:
                data, findings, n_refs = verify(run["source"], run["category"], cfg,
                                                hist_path, confirmed_by=engineer)
        except Exception as exc:
            raise HTTPException(400, str(exc))
        store.apply_remembered(
            run["filename"], findings, user_id=user["id"]
        )
        store.con.execute(
            "UPDATE runs SET findings=? WHERE id=? AND user_id=?",
            (
                json.dumps([f.to_dict() for f in findings]),
                run_id,
                user["id"],
            ),
        )
        store.con.commit()
        status, message = validation_of(data)
        check_outcomes = outcome_collector.build(data, findings, cfg, run["category"])
        path.write_text(json.dumps({
            "preview": build_preview(data, findings),
            "image": image_overlay(data, findings),
            "title_block": data.title_block, "units": data.units, "source_type": data.source,
            "image_kind": data.image_kind, "n_refs": n_refs, "notes": data.notes,
            "datum_references": [
                reference.to_dict() for reference in data.datum_references
            ],
            "validation": {"status": status, "message": message},
            "check_outcomes": check_outcomes,
        }), encoding="utf-8")
        return {"id": run_id, "validation": status, "counts": counts([f.to_dict() for f in findings])}
    
    @app.get("/api/runs/{run_id}/audit")
    def audit_history(run_id: int, user=Depends(require_user)):
        """Return the review audit history for one run."""
        run = store.get_run(run_id, user_id=user["id"])

        if not run:
            raise HTTPException(404, "Run not found")

        return {
            "run_id": run_id,
            "history": store.get_audit_history(
                run_id, user_id=user["id"]
            ),
        }

    
    @app.patch("/api/runs/{run_id}/findings/{finding_ref}")
    async def set_status(
        run_id: int,
        finding_ref: str,
        body: FindingStatusRequest,
        user=Depends(require_user),
    ):
        """Update a finding using its index or stable finding ID."""

        run = store.get_run(run_id, user_id=user["id"])
        if not run:
            raise HTTPException(404, "Run not found")

        try:
            if finding_ref.isdigit():
                index = int(finding_ref)
                if index < 0 or index >= len(run["findings"]):
                    raise IndexError(
                        f"Finding index {index} is out of range."
                    )
                finding = run["findings"][index]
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

            store.update_finding(
                run_id,
                finding_ref if not finding_ref.isdigit() else int(finding_ref),
                body.status,
                body.note,
                reviewer=body.reviewer,
                user_id=user["id"],
            )

            updated_run = store.get_run(run_id, user_id=user["id"])
            updated_finding = next(
                f for f in updated_run["findings"]
                if f["finding_id"] == finding["finding_id"]
            )

            if updated_finding["status"] == "not_applicable":
                store.remember(
                    updated_run["filename"],
                    Finding(
                        updated_finding["severity"],
                        updated_finding["code"],
                        updated_finding["title"],
                        updated_finding["message"],
                        tuple(updated_finding["location"])
                        if updated_finding["location"] else None,
                        updated_finding["evidence"],
                        updated_finding["status"],
                        updated_finding["note"],
                        finding_id=updated_finding["finding_id"],
                        page_number=updated_finding.get("page_number"),
                    ),
                    user_id=user["id"],
                )

        except (ValueError, IndexError) as exc:
            raise HTTPException(400, str(exc))

        return {
            "finding": updated_finding,
            "counts": counts(updated_run["findings"]),
        }

    @app.post("/api/runs/{run_id}/signoff")
    async def signoff(
        run_id: int,
        request: Request,
        user=Depends(require_user),
    ):
        """Sign off only after every finding is reviewed and any image is confirmed as a drawing."""
        body = await request.json()
        run = store.get_run(run_id, user_id=user["id"])
        if not run:
            raise HTTPException(404, "Run not found")
        if run["image_kind"] == "cad_inspection":
            raise HTTPException(
                409,
                "CAD inspection images require their dedicated manual review workflow; "
                "2D drawing sign-off is not available.",
            )
        path = cache_path(run_id, user["id"])
        info = json.loads(path.read_text(encoding="utf-8")) if path.exists() else None
        if info is None:
            raise HTTPException(409, "Validation record is unavailable. Sign-off cannot be verified.")
        if info.get("source_type") == "image" and info["validation"]["status"] != "likely_drawing":
            raise HTTPException(409, "Image validation is not confirmed. Manual review is required before sign-off.")
        try:
            store.sign_off(
                run_id,
                body.get("engineer", ""),
                user_id=user["id"],
            )
        except ValueError as exc:
            raise HTTPException(400, str(exc))
        run = store.get_run(run_id, user_id=user["id"])
        return {"signoff": run["signoff"], "signed_at": run["signed_at"]}

    @app.get("/api/runs/{run_id}/report.pdf")
    def report_pdf(run_id: int, user=Depends(require_user)):
        """The current state of a run (including review decisions) as a PDF."""
        run = store.get_run(run_id, user_id=user["id"])
        if not run:
            raise HTTPException(404, "Run not found")
        path = cache_path(run_id, user["id"])
        info = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
        out = account_preview_dir(user["id"]) / f"{run_id}.pdf"
        build_pdf(str(out), title=run["filename"], category=run["category"], findings=run["findings"],
                  preview=info.get("preview"), title_block=info.get("title_block"), units=info.get("units", ""),
                  signoff=run["signoff"], source_type=info.get("source_type", ""),
                  check_outcomes=info.get("check_outcomes"),
                  audit_history=store.get_audit_history(
                      run_id, user_id=user["id"]
                  ),
                  history_matches=info.get("history_matches"))
        stem = os.path.splitext(os.path.basename(run["filename"]))[0] or "drawing"
        return FileResponse(out, media_type="application/pdf", filename=f"{stem}_report.pdf")

    @app.get("/api/metrics/acceptance")
    def acceptance(user=Depends(require_user)):
        """Acceptance statistics for the logged-in account."""
        return acceptance_stats(
            os.path.join(data_dir, "reviews.db"),
            user["id"],
        )

    @app.get("/api/history")
    def history(user=Depends(require_user)):
        """Approved reference drawings."""
        return [d for d in HistoryDB(hist_path).list() if d["approved"]]

    @app.post("/api/history")
    async def history_add(file: UploadFile = File(...), drawing_id: str = Form(...), category: str = Form(...), user=Depends(require_admin)):
        """Add an approved DXF drawing to the history database."""
        if category not in CATEGORY_IDS or not drawing_id.strip():
            raise HTTPException(400, "A drawing ID and a valid category are required.")
        with tempfile.NamedTemporaryFile(suffix=".dxf", delete=False) as handle:
            shutil.copyfileobj(file.file, handle)
        try:
            HistoryDB(hist_path).add(drawing_id.strip(), category, extract(handle.name, cfg["outline_layers"]), cfg=cfg,)
        except ApprovedDrawingExists as exc:
            raise HTTPException(409, str(exc))
        except Exception as exc:
            raise HTTPException(400, f"Could not read DXF: {exc}")
        finally:
            os.unlink(handle.name)
        return {"id": drawing_id.strip()}

    @app.delete("/api/history/{drawing_id}")
    def history_delete(drawing_id: str, user=Depends(require_admin)):
        """Remove an approved reference drawing."""
        if not HistoryDB(hist_path).delete(drawing_id):
            raise HTTPException(404, "Not found")
        return {"ok": True}

    # React single-page app (only when built)
    if (dist / "index.html").exists():
        if (dist / "assets").exists():
            app.mount("/assets", StaticFiles(directory=dist / "assets"), name="assets")

        @app.get("/{full_path:path}", include_in_schema=False)
        def spa(full_path: str):
            if full_path.startswith("api/"):
                raise HTTPException(404, "Not found")
            target = (dist / full_path).resolve()
            if full_path and target.is_file() and dist.resolve() in target.parents:
                return FileResponse(target)
            return FileResponse(dist / "index.html")      # client-side routes such as /runs/3
    else:
        @app.get("/", include_in_schema=False)
        def no_frontend():
            return JSONResponse({"message": "API is running but the React frontend is not built. "
                                 "Run: cd frontend && npm install && npm run build. API docs: /docs"})
    return app


def serve(host="127.0.0.1", port=8000, data_dir=DATA_DIR):
    """Start the JSON API; it also serves the built React frontend."""
    import uvicorn
    print(f"React app + API: http://{host}:{port}   (API docs: http://{host}:{port}/docs)")
    uvicorn.run(create_api_app(data_dir), host=host, port=port)








