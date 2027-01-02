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
              signoff=None, source_type="", check_outcomes=None, audit_history=None,
              history_matches=None):
    """Create ``path`` (a .pdf) and return it."""
    import pymupdf
    open_counts = {k: sum(f["severity"] == k and f["status"] == "open" for f in findings)
                   for k in SEVERITY_COLOUR}
    rows = []
    for number, f in enumerate(findings, 1):
        colour = SEVERITY_COLOUR[f["severity"]]
        extra = ""
        if f.get("code") == "AI003":
            extra += (
                "<br/><b>Association status: Not verified - engineer review required.</b>"
                "<br/>No sufficiently confident dimension-to-feature relationship was established. "
                "Any nearby geometry is only a review hint, not proof of association."
            )
        if f.get("evidence"):
            extra += f"<br/><i>{_e(f['evidence'])}</i>"
        if f.get("suggested_verification"):
            extra += f"<br/>Suggested check: {_e(f['suggested_verification'])}"
        if f.get("standard_reference"):
            extra += f"<br/>Standard reference: {_e(f['standard_reference'])}"
        if f.get("note"):
            extra += f"<br/>Engineer note: {_e(f['note'])}"
        if f.get("finding_id"):
            extra += f"<br/>Finding ID: {_e(f['finding_id'])}"
        page = f.get("page_number")
        if page is not None:
            extra += f"<br/>PDF page: {_e(page)}"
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
    if history_matches is not None:
        history_rows = []
        for match in history_matches:
            signals = match.get("signals") or {}
            score = match.get("score")
            score_text = f"{score:.1f}/100" if isinstance(score, (int, float)) else "n/a"

            def describe_signal(label, value):
                return f"{label}: {value:.5f}" if value is not None else f"{label}: not compared"

            signal_text = "; ".join((
                describe_signal("Size", signals.get("size_relative_difference")),
                describe_signal("Circular layout", signals.get("circle_layout_difference")),
                describe_signal("Dimension pattern", signals.get("dimension_pattern_difference")),
            ))
            history_rows.append(
                f"<tr><td>{_e(match.get('id'))}</td>"
                f"<td>{_e(score_text)}</td><td>{_e(signal_text)}</td></tr>"
            )
        history_rows_html = "".join(history_rows) or (
            "<tr><td colspan='3'>No approved references met the similarity filters.</td></tr>"
        )
        history_section = (
            "<h2>Historical similarity</h2>"
            "<p>References are retrieval aids, not proof of correctness or approval. "
            "The heuristic score ranks candidates; it is not a probability or confidence value. "
            "Smaller difference signals rank closer.</p>"
            "<table width='100%' border='1' cellpadding='4'>"
            "<tr><td><b>Approved reference</b></td><td><b>Heuristic score</b></td>"
            "<td><b>Ranking-signal differences</b></td></tr>"
            f"{history_rows_html}</table>"
        )
    else:
        history_section = ""

    revision_findings = [
        finding for finding in findings
        if str(finding.get("code", "")).startswith("REV")
    ]
    if revision_findings:
        revision_rows = "".join(
            f"<tr><td>{_e(finding.get('code'))}</td>"
            f"<td><b>{_e(finding.get('title'))}</b><br/>{_e(finding.get('message'))}</td></tr>"
            for finding in revision_findings
        )
        revision_section = (
            "<h2>Revision comparison summary</h2>"
            f"<p>{len(revision_findings)} comparison item(s); changes are review prompts, "
            "not automatic approval or rejection.</p>"
            "<table width='100%' border='1' cellpadding='4'>"
            f"<tr><td><b>Code</b></td><td><b>Comparison item</b></td></tr>{revision_rows}</table>"
        )
    else:
        revision_section = ""

    if audit_history is not None:
        audit_rows = []
        for entry in audit_history:
            changed_at = entry.get("changed_at")
            changed_text = (
                datetime.fromtimestamp(changed_at).strftime("%Y-%m-%d %H:%M:%S")
                if changed_at is not None else "n/a"
            )
            audit_rows.append(
                "<div style='border:1px solid #bbb;padding:6px;margin:6px 0'>"
                f"<b>Finding ID:</b> {_e(entry.get('finding_id'))}<br/>"
                f"<b>Status:</b> {_e(entry.get('previous_status'))} -&gt; "
                f"{_e(entry.get('new_status'))}<br/>"
                f"<b>Reviewer:</b> {_e(entry.get('reviewer')) or 'Not specified'}<br/>"
                f"<p><b>Decision note:</b> {_e(entry.get('note')) or 'None'}</p>"
                f"<b>Changed at:</b> {_e(changed_text)}"
                "</div>"
            )
        audit_rows_html = "".join(audit_rows) or "<p>No review changes recorded.</p>"
        audit_section = (
            "<h2>Review audit history</h2>"
            f"{audit_rows_html}"
        )
    else:
        audit_section = ""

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
{history_section}
{audit_section}
{revision_section}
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
