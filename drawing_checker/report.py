"""Render HTML reports and drawing previews for checker results."""
import html, json, math
from pathlib import Path
import ezdxf
from ezdxf import path as ezpath
from datetime import datetime
from .ui import shell, esc
from .ai.dimension_parser import REVIEW_CONFIDENCE
from .ai.image_validator import classifier_fallback_notice
from .geometry import attach_geometry_highlights

COLORS = {"ERROR": "#d93025", "WARNING": "#e8a200", "SUGGESTION": "#1a73e8"}
RESOLVED = ("accepted", "corrected", "not_applicable", "rejected")


def render_svg(dxf_path, findings, highlight=None, max_height="560px", standalone=False):
    """Render a DXF preview and mark findings that have locations."""
    doc = ezdxf.readfile(dxf_path)
    msp = doc.modelspace()
    shapes, xs, ys = [], [], []

    def add_poly(pts, stroke="#222"):
        """Store a flattened DXF path as a polyline for later SVG rendering."""
        pts = [(p[0], p[1]) for p in pts]
        if len(pts) < 2:
            return
        xs.extend(p[0] for p in pts); ys.extend(p[1] for p in pts)
        shapes.append(("poly", pts, stroke))

    def handle(e):
        """Convert supported DXF entities and nested dimension graphics to shapes."""
        t = e.dxftype()
        if t in ("LINE", "ARC", "CIRCLE", "LWPOLYLINE", "POLYLINE", "ELLIPSE", "SPLINE"):
            try:
                p = ezpath.make_path(e)
                add_poly(list(p.flattening(0.2)), "#888" if "CENTER" in e.dxf.layer.upper() else "#222")
            except Exception:
                pass
        elif t in ("TEXT", "MTEXT"):
            txt = e.dxf.text if t == "TEXT" else e.plain_text()
            ins = e.dxf.insert
            h = e.dxf.get("height", None) or e.dxf.get("char_height", 2.5)
            xs.append(ins.x); ys.append(ins.y)
            color = next(
                (
                    COLORS[finding.severity]
                    for finding in findings
                    if finding.location
                    and math.dist(finding.location, (ins.x, ins.y)) <= 1e-6
                ),
                "#333",
            )
            shapes.append(
                ("text", (ins.x, ins.y), txt.replace("\n", " "), float(h), color)
            )
        elif t == "DIMENSION":
            try:
                for v in e.virtual_entities():
                    if v.dxftype() == "LINE":
                        add_poly([v.dxf.start, v.dxf.end], "#2a7")
                    elif v.dxftype() in ("TEXT", "MTEXT"):
                        handle(v)
            except Exception:
                pass
        elif t == "INSERT":
            try:
                for v in e.virtual_entities():
                    handle(v)
            except Exception:
                pass

    for e in msp:
        handle(e)
    if not xs:
        return "<p>Preview unavailable</p>"
    x0, x1, y0, y1 = min(xs), max(xs), min(ys), max(ys)
    pad = max(x1 - x0, y1 - y0) * 0.08 + 5
    W, H = x1 - x0 + 2 * pad, y1 - y0 + 2 * pad
    fx = lambda x: x - x0 + pad
    fy = lambda y: y1 - y + pad
    if standalone:   # for the desktop viewer: fixed size, white background
        out = [f'<svg viewBox="0 0 {W:.1f} {H:.1f}" width="{W*6:.0f}" height="{H*6:.0f}" '
               f'xmlns="http://www.w3.org/2000/svg"><rect x="0" y="0" width="{W:.1f}" height="{H:.1f}" fill="#fff"/>']
    else:
        mh = "" if max_height in (None, "none") else f"max-height:{max_height};"
        out = [f'<svg viewBox="0 0 {W:.1f} {H:.1f}" xmlns="http://www.w3.org/2000/svg" '
               f'style="width:100%;{mh}background:#fff">']
    for s in shapes:
        if s[0] == "poly":
            pts = " ".join(f"{fx(x):.2f},{fy(y):.2f}" for x, y in s[1])
            out.append(f'<polyline points="{pts}" fill="none" stroke="{s[2]}" stroke-width="0.35"/>')
        else:
            (x, y), txt, h = s[1], s[2], s[3]
            out.append(f'<text x="{fx(x):.2f}" y="{fy(y):.2f}" font-size="{h:.2f}" '
                       f'fill="{s[4]}">{html.escape(txt)}</text>')
    for i, f in enumerate(findings, 1):
        if not f.location and not f.highlight_geometry:
            continue
        c = COLORS[f.severity]
        on = highlight is None or highlight == i - 1
        op = 1 if on else 0.25
        r = pad * (0.55 if highlight == i - 1 else 0.35)
        sw = 1.6 if highlight == i - 1 else 0.8
        out.append(f'<g class="mk" id="m{i - 1}" opacity="{op}">')
        for path_points in f.highlight_geometry or []:
            if len(path_points) < 2:
                continue
            points = " ".join(
                f"{fx(point[0]):.2f},{fy(point[1]):.2f}"
                for point in path_points
            )
            out.append(
                f'<polyline points="{points}" fill="none" stroke="{c}" '
                f'stroke-width="{max(0.35, pad * 0.03):.2f}" '
                'stroke-linecap="round" stroke-linejoin="round"/>'
            )
        if f.location:
            out.append(
                f'<circle cx="{fx(f.location[0]):.2f}" cy="{fy(f.location[1]):.2f}" '
                f'r="{r:.2f}" fill="none" stroke="{c}" stroke-width="{sw}"/>'
                f'<text x="{fx(f.location[0]) + pad*0.4:.2f}" y="{fy(f.location[1]) - pad*0.4:.2f}" '
                f'font-size="{pad*0.4:.2f}" fill="{c}" font-weight="bold">#{i}</text>'
            )
        out.append("</g>")
    out.append("</svg>")
    return "".join(out)


STATUS_LABEL = {"open": "Open", "accepted": "Accepted", "rejected": "Rejected",
                "corrected": "Corrected", "not_applicable": "Not applicable"}
SEV_CLASS = {"ERROR": "err", "WARNING": "warn", "SUGGESTION": "info"}
SRC_LABEL = {"dxf": "DXF", "pdf": "PDF", "image": "Image (OCR)"}

_JS = """
const RUN=__RUN__;const $=s=>document.querySelector(s),$$=s=>[...document.querySelectorAll(s)];
const LABEL=__LABELS__;let zoom=1,flt='all';
function setZoom(z){zoom=Math.max(.5,Math.min(6,z));const v=$('#vi');v.classList.remove('fit');v.style.width=(zoom*100)+'%'}
function fit(){zoom=1;const v=$('#vi');v.classList.add('fit');v.style.width='100%'}
function select(i,scroll){$$('.fnd').forEach(e=>e.classList.toggle('sel',+e.dataset.i===i));
 const svg=$('#vi svg');if(!svg)return;svg.classList.toggle('has-hl',i!==null);
 $$('.mk').forEach(m=>m.classList.toggle('hl',m.id==='m'+i));
 const m=$('#m'+i);if(m&&scroll)m.scrollIntoView({block:'nearest',inline:'nearest',behavior:'smooth'})}
function filter(f){flt=f;$$('.tab').forEach(t=>t.classList.toggle('on',t.dataset.f===f));apply()}
function apply(){let n=0;$$('.fnd').forEach(e=>{const ok=flt==='all'||(flt==='open'?e.dataset.status==='open':e.dataset.sev===flt);
 e.style.display=ok?'':'none';if(ok)n++});$('#none').style.display=n?'none':''}
function recount(){const c={ERROR:0,WARNING:0,SUGGESTION:0};let done=0,n=0;
 $$('.fnd').forEach(e=>{n++;if(e.dataset.status==='open')c[e.dataset.sev]++;else done++});
 const unresolved=c.ERROR+c.WARNING+c.SUGGESTION;
 $('#nE').textContent=c.ERROR;$('#nW').textContent=c.WARNING;$('#nS').textContent=c.SUGGESTION;
 $('#pr').style.width=(n?done/n*100:100)+'%';
 $('#prt').textContent=done+' reviewed; '+(n-done)+' unresolved';
 const st=$('#state');
const imageBlocked=!!(
 st &&
 st.dataset.image==='1' &&
 st.dataset.validation!=='likely_drawing'
);

if(st&&!st.dataset.signed){
 st.className='pill '+(unresolved||imageBlocked?'err':'warn');
 st.textContent=unresolved
  ?('Not ready: '+unresolved+' unresolved finding'+(unresolved>1?'s':''))
  :(imageBlocked?'Manual review required':'Ready for sign-off');
}

const b=$('#signbtn');
if(b){
 b.disabled=unresolved>0||imageBlocked;
 $('#signhint').textContent=unresolved>0
  ?unresolved+' finding(s) remain unreviewed ('+c.ERROR+' errors, '+c.WARNING+' warnings, '+c.SUGGESTION+' suggestions). Review every finding first.'
  :(imageBlocked
   ?'Image validation is not confirmed. Manual review is required.'
   :'All findings reviewed. Enter your name and sign off.');
}
}
async function setStatus(i,s){if(RUN===null)return;let note='';
 if(s==='corrected'){note=prompt('Enter the corrected reading or symbol:');if(note===null)return}
 const r=await fetch('/api/run/'+RUN+'/finding/'+i,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({status:s,note})});
 if(!r.ok){toast((await r.json()).detail||'Failed','err');return}
 const e=$('#f'+i);e.dataset.status=s;e.querySelector('.stp').textContent=LABEL[s];
 let rn=e.querySelector('.review-note');if(note){if(!rn){rn=document.createElement('div');rn.className='ev review-note';e.appendChild(rn)}rn.textContent='Reviewer correction: '+note}else if(rn)rn.remove();
 e.querySelectorAll('.seg button:not(.ro)').forEach(b=>b.classList.toggle('on',b.dataset.s===s));recount();apply();toast('Marked as '+LABEL[s])}
async function signOff(){const r=await fetch('/api/run/'+RUN+'/signoff',{method:'POST',headers:{'Content-Type':'application/json'},
 body:JSON.stringify({engineer:$('#eng').value})});
 if(r.ok){location.reload()}else{toast((await r.json()).detail||'Failed','err')}}
$$('.mk').forEach(m=>m.addEventListener('click',()=>{const i=+m.id.slice(1);select(i);$('#f'+i).scrollIntoView({block:'center',behavior:'smooth'})}));
$$('.fnd header').forEach(h=>h.addEventListener('click',()=>select(+h.parentElement.dataset.i,true)));
$('#vp').addEventListener('wheel',e=>{if(e.ctrlKey){e.preventDefault();setZoom(zoom*(e.deltaY<0?1.15:1/1.15))}},{passive:false});
recount();apply();
"""


def build_html(data, findings, n_refs, category, run_id=None, signoff=None,
               check_outcomes=None, history_matches=None):
    """Build a report page from drawing data and findings."""
    attach_geometry_highlights(data, findings)
    interactive = run_id is not None
    validation_status = "not_checked"
    if data.source == "image":
        for note in data.notes:
            if note.startswith("Image validation:"):
                if "likely_drawing" in note:
                    validation_status = "likely_drawing"
                elif "not_engineering" in note:
                    validation_status = "not_engineering"
                elif "cad_inspection" in note:
                    validation_status = "cad_inspection"
                elif "needs_review" in note:
                    validation_status = "needs_review"
                elif "insufficient_evidence" in note:
                    validation_status = "insufficient_evidence"

    n = len(findings)
    open_by = {k: sum(f.severity == k and f.status == "open" for f in findings) for k in COLORS}
    done = sum(f.status != "open" for f in findings)

    # DXF is vector-rendered; image/PDF previews use their embedded raster data.
    if data.source in ("pdf", "image") and data.preview_png_b64:
        image = f"<img alt='Drawing preview' src='data:image/png;base64,{data.preview_png_b64}'/>"
        if (
            data.source == "image"
            and validation_status == "likely_drawing"
            and data.image_size
            and (
                data.dimension_predictions
                or data.symbol_predictions
                or any(finding.highlight_geometry for finding in findings)
            )
        ):
            width, height = data.image_size
            marks = []
            for finding in findings:
                for path_points in finding.highlight_geometry or []:
                    points = " ".join(
                        f"{point[0]:.2f},{point[1]:.2f}"
                        for point in path_points
                    )
                    marks.append(
                        f"<polyline points='{points}' fill='none' "
                        f"stroke='{COLORS[finding.severity]}' "
                        "stroke-width='3' stroke-linejoin='round'/>"
                    )
            for prediction in data.dimension_predictions:
                if not prediction.bbox:
                    continue
                x0, y0, x1, y1 = prediction.bbox
                color = "#d93025" if (
                    prediction.needs_review
                    or prediction.confidence is None
                    or prediction.confidence < REVIEW_CONFIDENCE
                ) else "#188038"
                marks.append(
                    f"<rect x='{x0:.2f}' y='{y0:.2f}' width='{max(1, x1-x0):.2f}' "
                    f"height='{max(1, y1-y0):.2f}' fill='none' stroke='{color}' "
                    "stroke-width='3'/>"
                )
            for prediction in data.symbol_predictions:
                x0, y0, x1, y1 = prediction["bbox"]
                marks.append(
                    f"<rect x='{x0:.2f}' y='{y0:.2f}' width='{max(1, x1-x0):.2f}' "
                    f"height='{max(1, y1-y0):.2f}' fill='none' stroke='#7f56d9' "
                    "stroke-width='3'/>"
                )
            if marks:
                overlay = (
                    f"<svg viewBox='0 0 {width} {height}' preserveAspectRatio='none' "
                    "aria-label='Detected dimension text locations'>"
                    + "".join(marks) + "</svg>"
                )
                image = f"<div class='drawing-overlay'>{image}{overlay}</div>"
        preview = image
    elif data.source == "dxf" and data.dxf_path:
        preview = render_svg(data.dxf_path, findings, max_height="none")
    else:
        preview = "<div class='empty'>Preview unavailable</div>"

    if data.source == "image" and validation_status != "likely_drawing":
        if validation_status == "cad_inspection":
            message = (
                "This engineering-positive CAD inspection image requires dedicated "
                "manual review. No 2D drawing checks were run."
            )
        elif validation_status == "not_engineering":
            message = (
                "This image does not appear to be a valid engineering drawing. "
                "Please upload an engineering drawing."
            )
        else:
            message = (
                "The image could not be confidently identified as an engineering drawing. "
                "Please review it manually. No drawing checks were run."
            )
        fallback_notice = classifier_fallback_notice(data.notes)
        if fallback_notice and validation_status != "cad_inspection":
            message = f"{message} {fallback_notice}"
        body = (
            f"<div class='card'><h1>{'CAD inspection review' if validation_status == 'cad_inspection' else 'Image screening'}</h1>"
            f"<p class='lead'>{esc(message)}</p>{preview}</div>"
        )
        return shell(
            f"{'CAD inspection review' if validation_status == 'cad_inspection' else 'Image screening'} "
            f"- {Path(str(data.path)).name}",
            body,
            nav=interactive,
        )
    
    cad_dimension_rows = "".join(
        "<tr>"
        f"<td>{esc(d.dtype)}</td>"
        f"<td>{esc(f'{d.measurement:g}' if d.measurement is not None else '—')}</td>"
        f"<td>{esc(d.display_text or '—')}</td>"
        f"<td>{esc(d.entity_handle or '—')}</td>"
        "</tr>"
        for d in data.dims
    )

    cad_dimensions_section = ""
    if data.source == "dxf" and cad_dimension_rows:
        cad_dimensions_section = f"""
        <div class="card">
            <h2>CAD dimensions</h2>
            <div class="scroll-x">
                <table>
                    <thead>
                        <tr>
                            <th>Type</th>
                            <th>Geometry measurement</th>
                            <th>Rendered annotation</th>
                            <th>Entity handle</th>
                        </tr>
                    </thead>
                    <tbody>{cad_dimension_rows}</tbody>
                </table>
            </div>
            <div class="hint">
                Geometry measurements are extracted from CAD dimension entities.
                Rendered annotations may differ because of dimension style settings
                such as DIMLFAC. This table does not constitute engineering approval.
            </div>
        </div>
        """
    # OCR extracted text (image input only)
    ocr_section = ""

    if data.source == "image":
        if data.texts:
            ocr_rows = "".join(
                f"<li>{html.escape(t.text)}</li>"
                for t in data.texts
            )
        else:
            ocr_rows = "<li>No text detected in image.</li>"

        associations_by_dimension = {}
        for association in data.dimension_associations:
            associations_by_dimension.setdefault(
                association["dimension_index"], []
            ).append(association)

        def display_callout_context(prediction):
            raw = (prediction.raw_text or "").upper()
            if "CSK" in raw or "COUNTERSINK" in raw or "COUNTER SINK" in raw:
                return "Countersink (text callout)"
            if "CBORE" in raw or "COUNTER BORE" in raw:
                return "Counterbore (text callout)"
            if "SFACE" in raw or "SPOTFACE" in raw:
                return "Spotface (text callout)"
            return "—"

        def display_tolerance(prediction):
            parts = []
            if prediction.tolerance_upper is not None:
                parts.append(f"+{prediction.tolerance_upper:g}")
            if prediction.tolerance_lower is not None:
                parts.append(f"{prediction.tolerance_lower:g}")
            return " / ".join(parts) or "—"

        dimension_rows_list = []
        for i, d in enumerate(data.dimension_predictions):
            associations = associations_by_dimension.get(i, [])
            review_candidates = [
                a for a in associations
                if a.get("method") == "nearby_feature_review_candidate"
            ]
            supported_candidates = [
                a for a in associations
                if a.get("method") in (
                    "text_leader_to_feature",
                    "dimension_extension_pair",
                )
            ]

            candidate = (
                supported_candidates[0] if supported_candidates
                else review_candidates[0] if review_candidates
                else None
            )

            feature_label = (
                candidate.get("feature_type", "unknown")
                if candidate else "Not established"
            )
            association_confidence = (
                f"{candidate.get('confidence', 0.0):.3f}"
                if candidate else "n/a"
            )

            if supported_candidates:
                association_status = "Supported candidate - engineer verification"
            elif review_candidates:
                association_status = "Review only - unverified"
            else:
                association_status = "No association established"

            dimension_rows_list.append(
                "<tr>"
                f"<td>{esc(d.raw_text)}</td><td>{esc(d.value_text or f'{d.value:g}')}</td>"
                f"<td>{esc(str(d.quantity) if d.quantity is not None else '—')}</td>"
                f"<td>{esc(display_tolerance(d))}</td><td>{esc(d.unit or 'unspecified')}</td>"
                f"<td>{esc(d.dtype)}; {esc(display_callout_context(d))}</td>"
                f"<td>{esc(f'{d.confidence:.2f}' if d.confidence is not None else 'n/a')}</td>"
                f"<td>{esc(feature_label)}</td><td>{esc(association_confidence)}</td>"
                f"<td>{esc(association_status)}</td>"
                f"<td>{'Manual OCR review required' if d.needs_review or d.confidence is None or d.confidence < REVIEW_CONFIDENCE else 'Candidate - verify'}</td>"
                "</tr>"
            )
        dimension_rows = "".join(dimension_rows_list) or (
            "<tr><td colspan='11'>No dimension-like values detected.</td></tr>"
        )
        geometry = data.image_geometry
        geometry_summary = ""
        if geometry:
            view_regions = geometry.get("view_regions", [])
            view_rows = "".join(
                "<tr>"
                f"<td>{int(region.get('candidate_id', 0))}</td>"
                f"<td>{esc(region.get('label', 'unclassified'))}</td>"
                f"<td>{esc(', '.join(region.get('primitive_types', [])) or 'n/a')}</td>"
                f"<td>{int(region.get('primitive_count', 0))}</td>"
                f"<td>{esc(str([round(float(v), 1) for v in region.get('bbox', [])]))}</td>"
                "<td>Manual review required</td>"
                "</tr>"
                for region in view_regions
            )
            view_summary = (
                "<h3>Drawing view-region candidates</h3>"
                "<div class='scroll-x'><table><thead><tr>"
                "<th>ID</th><th>Classification</th><th>Geometry</th>"
                "<th>Elements</th><th>Pixel bounds</th><th>Review</th>"
                f"</tr></thead><tbody>{view_rows}</tbody></table></div>"
                if view_rows else
                "<h3>Drawing view-region candidates</h3>"
                "<p>No separate view regions detected.</p>"
            )
            geometry_summary = (
                view_summary +
                "<h3>Image geometry candidates</h3>"
                f"<p>{len(geometry.get('lines', []))} line segments, "
                f"{len(geometry.get('circles', []))} circles, "
                f"{len(geometry.get('arcs', []))} arc candidates, "
                f"{len(geometry.get('polygons', []))} polygons, "
                f"{len(geometry.get('slots', []))} slot candidates, and "
                f"{len(geometry.get('symmetry_candidates', []))} symmetry candidates detected.</p>"
                "<div class='hint'>Geometry is pixel-based and uncalibrated. "
                "It is not a source of exact engineering measurements.</div>"
            )
        association_note = ""
        if data.dimension_associations:
            association_note = (
                "<div class='hint'>Nearby-line associations are proximity-only candidates, "
                "not proof that a line defines a dimension.</div>"
            )
        symbol_rows = "".join(
            "<tr>"
            f"<td>{esc(prediction['class'])}</td>"
            f"<td>{float(prediction['confidence']):.2f}</td>"
            "</tr>"
            for prediction in data.symbol_predictions
        )
        symbol_summary = ""
        if symbol_rows:
            symbol_summary = (
                "<h3>Local model symbol candidates</h3>"
                "<div class='scroll-x'><table><thead><tr><th>Class</th><th>Confidence</th>"
                f"</tr></thead><tbody>{symbol_rows}</tbody></table></div>"
            )
        validation_status = "not_checked"
        validation_message = "Image validation was not performed."

        for note in data.notes:
            if note.startswith("Image validation:"):
                validation_message = note.replace("Image validation:", "").strip()
                if "likely_drawing" in note:
                    validation_status = "likely_drawing"
                elif "needs_review" in note:
                    validation_status = "needs_review"
                elif "insufficient_evidence" in note:
                    validation_status = "insufficient_evidence"

        validation_colors = {
            "likely_drawing": "#188038",
            "needs_review": "#b7791f",
            "insufficient_evidence": "#b7791f",
            "not_checked": "#666666",
        }

        validation_labels = {
            "likely_drawing": "Likely engineering drawing",
            "needs_review": "Manual review recommended",
            "insufficient_evidence": "Insufficient evidence",
            "not_checked": "Not checked",
        }

        validation_section = (
            "<div style='padding:12px;margin-bottom:14px;"
            "border-left:4px solid "
            f"{validation_colors[validation_status]};background:#f5f5f5'>"
            f"<strong>Image validation: "
            f"{validation_labels[validation_status]}</strong>"
            f"<p>{html.escape(validation_message)}</p>"
            "</div>"
        )
        ocr_section = f"""
        <div class="card">
            <h2>Image analysis</h2>
            {validation_section}
            <details class="ocr-raw">
                <summary>Show raw OCR text ({len(data.texts)} extracted items)</summary>
                <ul>{ocr_rows}</ul>
            </details>
            <h3>Dimension candidates</h3>
            <div class="scroll-x"><table><thead><tr><th>Original OCR text</th><th>Nominal text</th>
            <th>Quantity</th><th>Tolerance</th><th>Unit</th><th>Type</th><th>OCR confidence</th><th>Nearby feature candidate</th><th>Heuristic association score</th><th>Association status</th>
            <th>OCR review</th></tr></thead><tbody>{dimension_rows}</tbody></table></div>
            <div class="hint">Green boxes indicate parsed candidates; red boxes indicate low OCR confidence.
            OCR confidence measures text recognition, not engineering correctness. Candidates are not approved measurements.</div>
            {geometry_summary}
            {association_note}
            {symbol_summary}
        </div>
        """

    # Static and interactive reports share finding cards; only persisted web
    # runs include review action buttons.
    cards = []
    dimension_group_open = False
    revision_findings = [f for f in findings if f.code.startswith("REV")]
    revision_section = ""
    if revision_findings:
        revision_items = "".join(
            f"<li><span class='pill gray'>{esc(f.code)}</span> "
            f"<b>{esc(f.title)}</b>: {esc(f.message)}</li>"
            for f in revision_findings
        )
        revision_section = (
            "<div class='card'><h2>Revision comparison summary</h2>"
            f"<p>{len(revision_findings)} comparison item(s); changes are review prompts, "
            "not automatic approval or rejection.</p>"
            f"<ul>{revision_items}</ul></div>"
        )

    for i, f in enumerate(findings):
        is_ai_dimension = (
            f.code == "AI001"
            and data.source == "image"
            and f.severity == "SUGGESTION"
        )
        if is_ai_dimension and not dimension_group_open:
            cards.append(
                "<section class='dimension-review-group'>"
                "<h3>AI dimension candidates</h3>"
                "<p class='hint'>Each candidate needs individual verification. "
                "OCR readings are not confirmed engineering dimensions.</p>"
            )
            dimension_group_open = True
        elif not is_ai_dimension and dimension_group_open:
            cards.append("</section>")
            dimension_group_open = False
        ev = f"<div class='ev'>{esc(f.evidence)}</div>" if f.evidence else ""
        reviewer_note = (
            f"<div class='ev review-note'>Reviewer correction: {esc(f.note)}</div>"
            if f.note else ""
        )
        conf = (
            f"<div class='ev'>Confidence: {f.confidence:.2f}</div>"
            if f.confidence is not None else ""
        )
        guidance = (
            f"<div class='hint'>{esc(f.suggested_verification)}</div>"
            if f.suggested_verification else ""
        )
        standard_ref = (
            f"<div class='hint'>Standard reference: {esc(f.standard_reference)}</div>"
            if f.standard_reference else ""
        )
        page_ref = (
            f"<div class='hint'>PDF page: {f.page_number}</div>"
            if f.page_number is not None else ""
        )
        seg = ""
        if interactive:
            btns = "".join(f"<button data-s='{s}' class='{'ro' if s == 'open' else ('on' if f.status == s else '')}' onclick=\"setStatus({i},'{s}')\">{lbl}</button>"
                           for s, lbl in (("accepted", "Accept"), ("rejected", "Reject"), ("corrected", "Corrected"),
                                          ("not_applicable", "Not applicable"), ("open", "Reopen")))
            seg = f"<div class='seg'>{btns}</div>"
        cards.append(
            f"<article class='fnd' id='f{i}' data-i='{i}' data-sev='{f.severity}' data-status='{f.status}' "
            f"data-fid='{esc(f.finding_id)}'>"
            f"<header><span class='pill {SEV_CLASS[f.severity]}'>{f.severity}</span><span class='pill gray'>{esc(f.code)}</span>"
            f"<h4>{esc(f.title)}</h4><span class='pill gray stp'>{STATUS_LABEL[f.status]}</span></header>"
            f"<p>{esc(f.message)}</p><div class='hint'>Finding ID: <code>{esc(f.finding_id)}</code></div>"
            f"{page_ref}{ev}{conf}{guidance}{standard_ref}{reviewer_note}{seg}</article>")
    if dimension_group_open:
        cards.append("</section>")
    if not cards:
        cards.append("<div class='card empty'>No issues found. Nice work.</div>")

    # title block + meta
    missing = "<span class='pill err'>missing</span>"
    tb_rows = "".join(
        f"<dt>{esc(k.replace('_', ' ').title())}</dt><dd>{esc(v) if v else missing}</dd>"
        for k, v in data.title_block.items()) or "<dt>Title block</dt><dd><span class='pill warn'>not detected</span></dd>"
    meta = (f"<dt>Category</dt><dd>{esc(category)}</dd><dt>Input</dt><dd>{SRC_LABEL.get(data.source, data.source)}</dd>"
            f"<dt>Units</dt><dd>{esc(data.units)}</dd><dt>Approved refs</dt><dd>{n_refs}</dd>"
            f"<dt>Generated</dt><dd>{datetime.now():%Y-%m-%d %H:%M}</dd>")
    datum_rows = "".join(
        "<tr>"
        f"<td>{esc(reference.label)}</td>"
        f"<td>{esc(reference.role.replace('_', ' '))}</td>"
        f"<td>{esc(reference.modifier or '—')}</td>"
        f"<td>{esc(reference.source)}</td>"
        f"<td>{esc(reference.raw_text)}</td>"
        f"<td>{esc(reference.relationship_status.replace('_', ' '))}</td>"
        f"<td>{esc(reference.target_entity_handle or ', '.join(reference.target_candidates) or 'Not resolved')}"
        f"{f' ({reference.target_entity_type})' if reference.target_entity_type else ''}</td>"
        f"<td>{esc(reference.relationship_evidence or 'No explicit leader relationship found.')}</td>"
        "<td>Engineer verification required</td>"
        "</tr>"
        for reference in data.datum_references
    )
    datum_section = (
        "<div class='card'><h2>Datum references</h2>"
        "<p>An explicit DXF LEADER can identify a target-entity candidate. "
        "Every relationship remains subject to engineer verification.</p>"
        "<div class='scroll-x'><table><thead><tr><th>Label</th><th>Role</th>"
        "<th>Modifier</th><th>Source</th><th>Evidence text</th><th>Relationship</th>"
        "<th>Target entity</th><th>Relationship evidence</th><th>Review status</th>"
        f"</tr></thead><tbody>{datum_rows}</tbody></table></div></div>"
        if datum_rows else ""
    )

    if check_outcomes is None:
        outcome_section = (
            "<div class='card'><h2>Rule execution ledger</h2>"
            "<p>No check execution ledger was recorded for this report; no outcomes were reconstructed.</p></div>"
        )
    else:
        outcome_labels = {
            "passed": "Passed",
            "failed": "Failed",
            "not_applicable": "Not applicable",
            "skipped": "Skipped",
            "unsupported": "Unsupported",
        }
        outcome_rows = []
        for check in check_outcomes.get("checks", []):
            status = check.get("status", "unknown")
            reason = check.get("reason")
            if not reason and status == "failed":
                reason = "See findings with this rule code."
            elif not reason and status == "passed":
                reason = "Completed without generating a finding."
            outcome_rows.append(
                "<tr>"
                f"<td>{esc(check.get('code'))}</td><td>{esc(check.get('title'))}</td>"
                f"<td>{esc(outcome_labels.get(status, status))}</td>"
                f"<td>{check.get('finding_count', 0)}</td>"
                f"<td>{esc(reason or 'No additional reason recorded.')}</td>"
                "</tr>"
            )
        summary = check_outcomes.get("summary", {})
        outcome_section = (
            "<div class='card'><h2>Rule execution ledger</h2>"
            f"<p>{summary.get('passed', 0)} passed; {summary.get('failed', 0)} failed; "
            f"{summary.get('skipped', 0)} skipped; "
            f"{summary.get('not_applicable', 0)} not applicable; "
            f"{summary.get('unsupported', 0)} unsupported.</p>"
            "<div class='scroll-x'><table><thead><tr><th>Rule</th><th>Check</th><th>Outcome</th>"
            f"<th>Findings</th><th>Reason</th></tr></thead><tbody>{''.join(outcome_rows)}</tbody></table></div>"
            "</div>"
        )

    history_section = ""
    if history_matches is not None:
        history_rows = []
        for match in history_matches:
            signals = match.get("signals") or {}
            score = match.get("score")
            score_text = f"{score:.1f}/100" if isinstance(score, (int, float)) else "n/a"
            differences = (
                ("Size", signals.get("size_relative_difference")),
                ("Circular layout", signals.get("circle_layout_difference")),
                ("Dimension pattern", signals.get("dimension_pattern_difference")),
            )
            signal_text = "; ".join(
                f"{label}: {value:.5f}" if value is not None
                else f"{label}: not compared"
                for label, value in differences
            )
            history_rows.append(
                "<tr>"
                f"<td>{esc(match.get('id'))}</td>"
                f"<td>{esc(score_text)}</td>"
                f"<td>{esc(signal_text)}</td>"
                "</tr>"
            )
        history_body = "".join(history_rows) or (
            "<tr><td colspan='3'>No approved references met the similarity filters.</td></tr>"
        )
        history_section = (
            "<div class='card'><h2>Historical similarity</h2>"
            "<p>References are retrieval aids, not proof of correctness or approval. "
            "The heuristic score ranks candidates; it is not a probability or confidence value. "
            "Smaller difference signals rank closer.</p>"
            "<div class='scroll-x'><table><thead><tr><th>Approved reference</th>"
            f"<th>Heuristic score</th><th>Ranking-signal differences</th></tr></thead>"
            f"<tbody>{history_body}</tbody></table></div></div>"
        )

    # sign-off
    if signoff:
        sign = f"<div class='banner ok'>Signed off by {esc(signoff)}. Final engineering approval recorded.</div>"
        state = "<span id='state' data-signed='1' class='pill ok'>Signed off</span>"
    else:
        state = (
            f"<span id='state' class='pill warn' "
            f"data-validation='{validation_status}' "
            f"data-image='{1 if data.source == 'image' else 0}'>"
            "Review pending</span>"
        )
        if interactive:
            sign = ("<div class='signbox'><h3 style='margin-top:0'>Final engineering approval</h3>"
                    "<div class='row'><input id='eng' placeholder='Engineer name'/>"
                    "<button id='signbtn' class='btn primary' onclick='signOff()'>Sign off drawing</button></div>"
                    "<div id='signhint' class='hint'></div></div>")
        else:
            sign = ("<div class='banner warn'>Final engineering approval: pending. This tool only recommends; "
                    "the responsible engineer reviews and releases the drawing.</div>")

    tabs = "".join(f"<button class='tab{' on' if f == 'all' else ''}' data-f='{f}' onclick=\"filter('{f}')\">{lbl}</button>"
                   for f, lbl in (("all", f"All ({n})"), ("ERROR", "Errors"), ("WARNING", "Warnings"),
                                  ("SUGGESTION", "Suggestions"), ("open", "Open only")))
    pct = (done / n * 100) if n else 100
    body = f"""
<div class='runhead'><h1>{esc(Path(str(data.path)).name)}</h1><span class='pill'>{esc(category)}</span>
<span class='pill gray'>{SRC_LABEL.get(data.source, data.source)}</span>{state}</div>
<div class='stats'>
 <div class='stat err'><div class='n' id='nE'>{open_by['ERROR']}</div><div class='l'>Open errors</div></div>
 <div class='stat warn'><div class='n' id='nW'>{open_by['WARNING']}</div><div class='l'>Open warnings</div></div>
 <div class='stat info'><div class='n' id='nS'>{open_by['SUGGESTION']}</div><div class='l'>Open suggestions</div></div>
 <div class='stat'><div class='n' id='prt' style='font-size:18px;padding:6px 0'>{done} reviewed; {n-done} unresolved</div>
  <div class='progress'><i id='pr' style='width:{pct:.0f}%'></i></div></div>
</div>
{outcome_section}
{history_section}
{revision_section}
{datum_section}
<div class='layout'>
 <section class='card sticky'>
  <div class='pv-bar'><h2>Drawing preview</h2>
   <button class='btn sm' onclick='setZoom(zoom/1.25)'>&minus;</button>
   <button class='btn sm' onclick='fit()'>Fit</button>
   <button class='btn sm' onclick='setZoom(zoom*1.25)'>+</button></div>
  <div class='vp' id='vp'><div class='vp-inner fit' id='vi'>{preview}</div></div>
  {cad_dimensions_section}
  {ocr_section}
  <div class='hint'>Click a marker or a finding to locate it. Ctrl + scroll to zoom.</div>
 </section>
 <section>
  <div class='tabs'>{tabs}</div>
  {''.join(cards)}
  <div id='none' class='card empty' style='display:none'>Nothing in this filter.</div>
  <div class='card' style='margin-top:16px'><h2>Title block</h2><dl class='kv'>{tb_rows}</dl>
   <h3>Report details</h3><dl class='kv'>{meta}</dl>{sign}</div>
 </section>
</div>"""
    script = _JS.replace("__RUN__", "null" if not interactive else str(int(run_id))).replace(
        "__LABELS__", json.dumps(STATUS_LABEL))
    return shell(f"Report - {Path(str(data.path)).name}", body, nav=interactive, script=script)


def build_preview(data, findings):
    """Preview payload for the React viewer: ``{'type': 'svg'|'image'|'none', 'content': str}``."""
    attach_geometry_highlights(data, findings)
    if data.source in ("pdf", "image") and data.preview_png_b64:
        return {
            "type": "image",
            "content": "data:image/png;base64," + data.preview_png_b64,
            "source": data.source,
            "page_count": data.page_count,
            "page_sizes": [
                {"page_number": index + 1, "width": size[0], "height": size[1]}
                for index, size in enumerate(data.page_sizes)
            ],
        }
    if data.source == "dxf" and data.dxf_path:
        return {"type": "svg", "content": render_svg(data.dxf_path, findings, max_height="none")}
    return {"type": "none", "content": ""}


def write_report(path, dxf_path, data, findings, n_refs, category,
                 check_outcomes=None, history_matches=None):
    """Write the generated HTML report to ``path`` using normalized results."""
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(build_html(
            data, findings, n_refs, category,
            check_outcomes=check_outcomes,
            history_matches=history_matches,
        ))