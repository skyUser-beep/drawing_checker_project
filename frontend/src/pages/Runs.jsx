import { useCallback, useEffect, useMemo, useState } from "react";
import { Link } from "react-router-dom";
import { api, formatTime } from "../api.js";
import { useToast } from "../components/Toast.jsx";
import { Pill, RunStatus } from "../components/ui.jsx";

export default function Runs() {
  const toast = useToast();
  const [runs, setRuns] = useState(null);
  const [query, setQuery] = useState("");
  const [category, setCategory] = useState("all");
  const [status, setStatus] = useState("all");

  const load = useCallback(() => api.runs().then(setRuns).catch((e) => toast(e.message, "err")), [toast]);
  useEffect(() => { load(); }, [load]);

  async function remove(run) {
    if (!window.confirm(`Delete the run for "${run.filename}"? This cannot be undone.`)) return;
    try {
      await api.deleteRun(run.id);
      toast("Run deleted");
      load();
    } catch (e) {
      toast(e.message, "err");
    }
  }

  const categories = useMemo(
    () => [...new Set((runs || []).map((run) => run.category))].sort(),
    [runs]
  );
  const summary = useMemo(() => (runs || []).reduce((value, run) => ({
    errors: value.errors + run.errors,
    warnings: value.warnings + run.warnings,
    suggestions: value.suggestions + run.suggestions,
    signed: value.signed + Number(Boolean(run.signoff)),
    pending: value.pending + Number(!run.signoff),
  }), { errors: 0, warnings: 0, suggestions: 0, signed: 0, pending: 0 }), [runs]);
  const visibleRuns = useMemo(() => {
    const needle = query.trim().toLowerCase();
    return (runs || []).filter((run) => {
      const matchesQuery = !needle || [run.filename, run.category, run.image_kind]
        .some((value) => String(value || "").toLowerCase().includes(needle));
      const matchesCategory = category === "all" || run.category === category;
      const matchesStatus = status === "all"
        || (status === "signed" && Boolean(run.signoff))
        || (status === "errors" && run.errors > 0)
        || (status === "pending" && !run.signoff && run.errors === 0);
      return matchesQuery && matchesCategory && matchesStatus;
    });
  }, [runs, query, category, status]);

  return (
    <div className="runs-page">
      <div className="page-heading">
        <div>
          <div className="eyebrow">INSPECTION RECORDS</div>
          <h1>Inspection runs</h1>
          <p className="lead">Search reports, review open findings, and track engineering sign-off.</p>
        </div>
        <Link className="btn primary heading-action" to="/">+ New inspection</Link>
      </div>

      {runs === null ? (
        <div className="card empty">Loading inspection records...</div>
      ) : runs.length === 0 ? (
        <div className="card empty runs-empty">
          <div className="empty-symbol" aria-hidden="true">⌕</div>
          <h2>No inspection runs yet</h2>
          <p>Upload a drawing to create your first review record.</p>
          <Link className="btn primary" to="/">Start an inspection</Link>
        </div>
      ) : (
        <>
          <section className="runs-summary" aria-label="Run summary">
            <article className="runs-summary-card"><span>RUNS IN LIST</span><b>{runs.length}</b><small>Recent records returned</small></article>
            <article className={`runs-summary-card${summary.errors ? " summary-danger" : " summary-positive"}`}><span>OPEN ERRORS</span><b>{summary.errors}</b><small>{summary.errors ? "Require attention" : "No open errors in these runs"}</small></article>
            <article className="runs-summary-card summary-warning"><span>OPEN WARNINGS</span><b>{summary.warnings}</b><small>Review before release</small></article>
            <article className="runs-summary-card summary-signed"><span>SIGNED OFF</span><b>{summary.signed}</b><small>{summary.pending} not yet signed off</small></article>
          </section>

          <section className="card runs-table-card">
            <div className="runs-table-heading">
              <div><h2>Drawing reviews</h2><p className="hint">{visibleRuns.length} of {runs.length} recent runs</p></div>
              <div className="run-filters">
                <label className="search-field">
                  <span className="search-icon" aria-hidden="true">⌕</span>
                  <input aria-label="Search inspection runs" value={query} onChange={(e) => setQuery(e.target.value)}
                         placeholder="Search drawing or category" />
                  {query && <button type="button" aria-label="Clear search" onClick={() => setQuery("")}>×</button>}
                </label>
                <select aria-label="Filter by category" value={category} onChange={(e) => setCategory(e.target.value)}>
                  <option value="all">All categories</option>
                  {categories.map((item) => <option key={item} value={item}>{item}</option>)}
                </select>
                <select aria-label="Filter by review status" value={status} onChange={(e) => setStatus(e.target.value)}>
                  <option value="all">All statuses</option>
                  <option value="errors">Open errors</option>
                  <option value="pending">Review pending</option>
                  <option value="signed">Signed off</option>
                </select>
              </div>
            </div>

            {visibleRuns.length ? (
              <div className="scroll-x">
                <table className="data-table">
                  <thead>
                    <tr><th>Drawing</th><th>Part category</th><th>Workflow</th><th>Findings</th><th>Review status</th><th>Checked</th><th>Actions</th></tr>
                  </thead>
                  <tbody>
                    {visibleRuns.map((run) => (
                      <tr key={run.id}>
                        <td><Link className="drawing-name" to={`/runs/${run.id}`}>{run.filename}</Link></td>
                        <td><Pill>{run.category}</Pill></td>
                        <td>{run.image_kind === "cad_inspection" ? <Pill tone="gray">CAD inspection</Pill> : <span className="workflow-label">2D drawing</span>}</td>
                        <td className="finding-counts">
                          <span className={run.errors ? "count-error" : "count-zero"} title="Open errors">{run.errors} <small>ERR</small></span>
                          <span className={run.warnings ? "count-warning" : "count-zero"} title="Open warnings">{run.warnings} <small>WARN</small></span>
                          <span className="count-suggestion" title="Open suggestions">{run.suggestions} <small>INFO</small></span>
                        </td>
                        <td><RunStatus run={run} /></td>
                        <td className="date-cell">{formatTime(run.created)}</td>
                        <td className="row-actions">
                          <Link className="btn sm" to={`/runs/${run.id}`}>Open report</Link>
                          <button className="btn sm danger" onClick={() => remove(run)}>Delete</button>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            ) : (
              <div className="empty filter-empty">
                <b>No runs match these filters.</b>
                <span>Change your search or reset the selected filters.</span>
                <button className="link-btn" onClick={() => { setQuery(""); setCategory("all"); setStatus("all"); }}>Clear filters</button>
              </div>
            )}
          </section>
          <p className="list-limit-note">The service returns up to 100 recent inspection records.</p>
        </>
      )}
    </div>
  );
}
