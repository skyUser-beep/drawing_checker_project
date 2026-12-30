"""Write a verification report as a PDF (PyMuPDF only; no extra dependency).

``build_pdf`` takes plain data (finding dicts, the preview payload used by the React viewer) so the same
function serves the CLI and the web API.
"""
import base64
import html
from datetime import datetime

SEVERITY_COLOUR = {"ERROR": "#b42318", "WARNING": "#b54708", "SUGGESTION": "#175cd3"}
STATUS_LABEL = {"open": "Open", "accepted": "Accepted", "rejected": "Rejected",
                "corrected": "Corrected", "not_applicable": "Not applicable"}
OUTCOME_LABEL = {
    "passed": "Passed",
    "failed": "Failed",
    "not_applicable": "Not applicable",
    "skipped": "Skipped",
    "unsupported": "Unsupported",
}


def _preview_png(preview):
    """PNG bytes for the drawing preview, or None when it cannot be produced."""
    import pymupdf
    if not preview or not preview.get("content"):
        return None
    try:
        if preview["type"] == "svg":
            doc = pymupdf.open(stream=preview["content"].encode("utf-8"), filetype="svg")
            return doc[0].get_pixmap(dpi=130).tobytes("png")
        if preview["type"] == "image":
            return base64.b64decode(preview["content"].split(",", 1)[1])
    except Exception:
        return None
    return None


def _e(value):
    return html.escape("" if value is None else str(value))


def build_pdf(path, *, title, category, findings, preview=None, title_block=None, units="",
              signoff=None, source_type="", check_outcomes=None):
    """Create ``path`` (a .pdf) and return it."""
    import pymupdf
    open_counts = {k: sum(f["severity"] == k and f["status"] == "open" for f in findings)
                   for k in SEVERITY_COLOUR}
    rows = []
    for number, f in enumerate(findings, 1):
        colour = SEVERITY_COLOUR[f["severity"]]
        extra = ""
        if f.get("evidence"):
            extra += f"<br/><i>{_e(f['evidence'])}</i>"
        if f.get("suggested_verification"):
            extra += f"<br/>Suggested check: {_e(f['suggested_verification'])}"
        if f.get("standard_reference"):
            extra += f"<br/>Standard reference: {_e(f['standard_reference'])}"
        if f.get("note"):
            extra += f"<br/>Engineer note: {_e(f['note'])}"
        rows.append(
            f"<tr><td>{number}</td><td style='color:{colour}'><b>{f['severity']}</b></td><td>{_e(f['code'])}</td>"
            f"<td><b>{_e(f['title'])}</b><br/>{_e(f['message'])}{extra}</td>"
            f"<td>{STATUS_LABEL.get(f['status'], f['status'])}</td></tr>")
    tb_rows = "".join(f"<tr><td>{_e(k.replace('_', ' ').title())}</td><td>{_e(v) or '<i>missing</i>'}</td></tr>"
                      for k, v in (title_block or {}).items())
    outcome_rows = []
    if check_outcomes:
        for check in check_outcomes.get("checks", []):
            status = check.get("status", "unknown")
            reason = check.get("reason")
            if not reason and status == "failed":
                reason = "See the finding(s) with this rule code in the findings table."
            elif not reason and status == "passed":
                reason = "The check completed without generating a finding."
            outcome_rows.append(
                f"<tr><td>{_e(check.get('code'))}</td><td>{_e(check.get('title'))}</td>"
                f"<td>{OUTCOME_LABEL.get(status, _e(status))}</td>"
                f"<td>{check.get('finding_count', 0)}</td><td>{_e(reason) or 'No additional reason recorded.'}</td></tr>"
            )
        if not outcome_rows:
            outcome_rows.append("<tr><td colspan='5'>No recorded check outcomes.</td></tr>")
        outcome_summary = check_outcomes.get("summary", {})
        outcome_section = (
            "<h2>Check execution outcomes</h2>"
            f"<p>{outcome_summary.get('passed', 0)} passed; {outcome_summary.get('failed', 0)} failed; "
            f"{outcome_summary.get('not_applicable', 0)} not applicable; "
            f"{outcome_summary.get('skipped', 0)} skipped; "
            f"{outcome_summary.get('unsupported', 0)} unsupported.</p>"
            "<table width='100%' border='1' cellpadding='4'>"
            "<tr><td><b>Code</b></td><td><b>Check</b></td><td><b>Outcome</b></td>"
            "<td><b>Findings</b></td><td><b>Reason</b></td></tr>"
            f"{''.join(outcome_rows)}"
            "</table>"
        )
    else:
        outcome_section = ""
    approval = (f"Signed off by {_e(signoff)}." if signoff else
                "Final engineering approval: pending. This report only recommends; the responsible engineer "
                "reviews and releases the drawing.")
    png = _preview_png(preview)
    archive = pymupdf.Archive()
    image_html = ""
    if png:
        archive.add(png, "preview.png")
        image_html = "<h2>Drawing</h2><p><img src='preview.png' width='480'/></p>"
    body = f"""
<h1>Drawing verification report</h1>
<p><b>{_e(title)}</b><br/>Category: {_e(category)} | Input: {_e(source_type) or 'n/a'} | Units: {_e(units) or 'n/a'}
 | Generated {datetime.now():%Y-%m-%d %H:%M}</p>
<p><b style='color:{SEVERITY_COLOUR["ERROR"]}'>{open_counts['ERROR']} open errors</b> |
<b style='color:{SEVERITY_COLOUR["WARNING"]}'>{open_counts['WARNING']} open warnings</b> |
<b style='color:{SEVERITY_COLOUR["SUGGESTION"]}'>{open_counts['SUGGESTION']} open suggestions</b></p>
<p>{approval}</p>
{image_html}
<h2>Findings ({len(findings)})</h2>
<table width='100%' border='1' cellpadding='4'>
<tr><td><b>#</b></td><td><b>Severity</b></td><td><b>Code</b></td><td><b>Finding</b></td><td><b>Status</b></td></tr>
{''.join(rows) or "<tr><td colspan='5'>No findings.</td></tr>"}
</table>
{outcome_section}
<h2>Title block</h2>
<table border='1' cellpadding='4'>{tb_rows or "<tr><td>Not detected</td></tr>"}</table>
"""
    css = "body{font-family:sans-serif;font-size:9pt} h1{font-size:18pt} h2{font-size:13pt} td{vertical-align:top}"
    story = pymupdf.Story(html=f"<html><body>{body}</body></html>", user_css=css, archive=archive)
    writer = pymupdf.DocumentWriter(path)
    page_box = pymupdf.paper_rect("a4")
    content_box = page_box + (36, 36, -36, -36)
    more = 1
    while more:
        device = writer.begin_page(page_box)
        more, _ = story.place(content_box)
        story.draw(device)
        writer.end_page()
    writer.close()
    return path
