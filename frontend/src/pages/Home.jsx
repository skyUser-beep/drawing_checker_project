import { useEffect, useMemo, useRef, useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { api, formatTime } from "../api.js";
import { useToast } from "../components/Toast.jsx";
import { Pill, RunStatus } from "../components/ui.jsx";

const UploadIcon = () => (
  <svg className="dz-icon" viewBox="0 0 32 32" fill="none" stroke="currentColor" strokeWidth="1.6"
       strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
    <path d="M16 21V5m0 0-5 5m5-5 5 5" />
    <path d="M7 19v7h18v-7M10 15H7a3 3 0 0 0-3 3v8h24v-8a3 3 0 0 0-3-3h-3" />
  </svg>
);

function StatCard({ label, value, note, tone }) {
  return (
    <article className={`dashboard-stat${tone ? ` ${tone}` : ""}`}>
      <div className="dashboard-stat-label">{label}</div>
      <div className="dashboard-stat-value">{value}</div>
      <div className="dashboard-stat-note">{note}</div>
    </article>
  );
}

export default function Home() {
  const navigate = useNavigate();
  const toast = useToast();
  const input = useRef();
  const [meta, setMeta] = useState(null);
  const [recent, setRecent] = useState([]);
  const [file, setFile] = useState(null);
  const [category, setCategory] = useState("default");
  const [imageKind, setImageKind] = useState("drawing");
  const [previous, setPrevious] = useState(null);
  const [useHistory, setUseHistory] = useState(true);
  const [dragging, setDragging] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  useEffect(() => {
    api.meta().then(setMeta).catch((e) => setError(e.message));
    api.runs().then(setRecent).catch((e) => setError(e.message));
  }, []);

  const summary = useMemo(() => recent.reduce((totals, run) => ({
    errors: totals.errors + run.errors,
    warnings: totals.warnings + run.warnings,
    suggestions: totals.suggestions + run.suggestions,
  }), { errors: 0, warnings: 0, suggestions: 0 }), [recent]);

  const categorySummary = useMemo(() => {
    const groups = new Map();
    recent.forEach((run) => {
      const current = groups.get(run.category) || { runs: 0, errors: 0, warnings: 0 };
      current.runs += 1;
      current.errors += run.errors;
      current.warnings += run.warnings;
      groups.set(run.category, current);
    });
    return (meta?.categories || [])
      .filter((item) => groups.has(item.id))
      .map((item) => ({ ...item, ...groups.get(item.id) }))
      .sort((a, b) => b.runs - a.runs || a.label.localeCompare(b.label));
  }, [meta, recent]);

  const pick = (candidate) => {
    if (!candidate) return;
    setFile(candidate);
    setError("");
  };

  async function submit(event) {
    event.preventDefault();
    if (!file) {
      setError("Choose a drawing first.");
      return;
    }
    setBusy(true);
    setError("");
    try {
      const { id } = await api.check(file, category, useHistory, imageKind, previous);
      navigate(`/runs/${id}`);
    } catch (e) {
      setError(e.message);
      toast(e.message, "err");
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="dashboard-page">
      <div className="page-heading dashboard-heading">
        <div>
          <div className="eyebrow">INSPECTION WORKSPACE</div>
          <h1>Drawing inspection overview</h1>
          <p className="lead">Review drawing quality, inspect findings, and track released engineering work.</p>
        </div>
        <Link className="btn primary heading-action" to="/runs">View inspection runs <span aria-hidden="true">→</span></Link>
      </div>

      <section className="dashboard-stats" aria-label="Recent inspection summary">
        <StatCard label="INSPECTION RUNS" value={recent.length} note="Recent records available" />
        <StatCard label="OPEN ERRORS" value={summary.errors} note={summary.errors ? "Require engineering attention" : "No open errors in recent runs"} tone={summary.errors ? "stat-error" : "stat-good"} />
        <StatCard label="OPEN WARNINGS" value={summary.warnings} note="Review before release" tone={summary.warnings ? "stat-warning" : ""} />
        <StatCard label="SUGGESTIONS" value={summary.suggestions} note="Advisory findings" tone="stat-info" />
      </section>

      <section className="dashboard-category card">
        <div className="section-heading">
          <div>
            <div className="eyebrow">PART CATEGORIES</div>
            <h2>Inspection activity</h2>
          </div>
          <span className="hint">Based on the recent runs returned by the local service</span>
        </div>
        {categorySummary.length ? (
          <div className="category-summary-grid">
            {categorySummary.map((item) => (
              <article className="category-summary-card" key={item.id}>
                <div className="category-summary-top"><b>{item.label}</b><span>{item.runs} run{item.runs === 1 ? "" : "s"}</span></div>
                <div className="category-summary-bar"><i style={{ width: `${Math.max(10, item.runs / recent.length * 100)}%` }} /></div>
                <div className="category-summary-bottom">
                  <span><i className="dot dot-error" />{item.errors} errors</span>
                  <span><i className="dot dot-warning" />{item.warnings} warnings</span>
                </div>
              </article>
            ))}
          </div>
        ) : (
          <div className="category-empty">Category summaries will appear after the first drawing is checked.</div>
        )}
      </section>

      <div className="inspection-workbench">
        <section className="upload-panel card">
          <div className="section-heading upload-heading">
            <div>
              <div className="eyebrow">NEW INSPECTION</div>
              <h2>Upload a drawing</h2>
              <p className="hint">Start a local verification. You review every finding before release.</p>
            </div>
            <Pill tone="ok">Local processing</Pill>
          </div>

          <form onSubmit={submit}>
            <label
              className={`dropzone${dragging ? " drag" : ""}${file ? " has-file" : ""}`}
              onDragEnter={(e) => { e.preventDefault(); setDragging(true); }}
              onDragOver={(e) => e.preventDefault()}
              onDragLeave={() => setDragging(false)}
              onDrop={(e) => { e.preventDefault(); setDragging(false); pick(e.dataTransfer.files[0]); }}
            >
              <input
                ref={input}
                className="vh"
                type="file"
                accept={meta?.accept?.join(",")}
                onChange={(e) => pick(e.target.files[0])}
              />
              <UploadIcon />
              <div className="dz-title">{file ? "Drawing selected" : "Drop drawing file to begin"}</div>
              <div className="dz-sub">or <u>browse files</u> · DXF, DWG, PDF, JPG, PNG, TIFF</div>
              {file ? (
                <div className="chosen">
                  <span className="chosen-mark" aria-hidden="true">✓</span>
                  <span><b>{file.name}</b><small>{Math.max(1, Math.round(file.size / 1024))} KB · Ready to inspect</small></span>
                  <button type="button" className="file-remove" aria-label="Remove selected drawing"
                          onClick={(event) => { event.preventDefault(); setFile(null); if (input.current) input.current.value = ""; }}>×</button>
                </div>
              ) : (
                <div className="dz-format-note">CAD geometry checks are available for DXF/DWG inputs.</div>
              )}
            </label>

            <div className="upload-options">
              <div className="field">
                <label htmlFor="part-category">Part category</label>
                <select id="part-category" value={category} onChange={(e) => setCategory(e.target.value)}>
                  {(meta?.categories || []).map((item) => (
                    <option key={item.id} value={item.id}>{item.label} — {item.desc}</option>
                  ))}
                </select>
              </div>
              <div className="field">
                <label htmlFor="image-kind">Raster workflow</label>
                <select id="image-kind" value={imageKind} onChange={(e) => setImageKind(e.target.value)}>
                  <option value="drawing">2D engineering drawing</option>
                  <option value="cad_inspection">3D CAD inspection · manual review</option>
                </select>
              </div>
            </div>

            <div className="upload-advanced">
              <label className="switch-row">
                <input type="checkbox" checked={useHistory} onChange={(e) => setUseHistory(e.target.checked)} />
                <span className="switch-copy"><b>Compare with approved drawings</b><small>Uses similar approved DXF references when available.</small></span>
              </label>
              <details className="revision-option">
                <summary>Compare with an earlier revision <span>Optional · DXF only</span></summary>
                <label className="field" htmlFor="previous-revision">Previous DXF file</label>
                <input id="previous-revision" type="file" accept=".dxf"
                       onChange={(e) => setPrevious(e.target.files[0] || null)} />
                {previous && <div className="hint">Selected: {previous.name}</div>}
              </details>
            </div>

            {error && <div className="alert err upload-error" role="alert">{error}</div>}
            <button className="btn primary big upload-submit" type="submit" disabled={busy || !meta}>
              {busy ? "Analysing drawing..." : "Start inspection"}
              {!busy && <span aria-hidden="true">→</span>}
            </button>
          </form>
        </section>

        <aside className="activity-panel card">
          <div className="section-heading">
            <div>
              <div className="eyebrow">RECENT ACTIVITY</div>
              <h2>Latest inspections</h2>
            </div>
            <Link className="text-link" to="/runs">All runs <span aria-hidden="true">→</span></Link>
          </div>
          {recent.length ? (
            <div className="recent-run-list">
              {recent.slice(0, 5).map((run) => (
                <Link className="recent-run-item" to={`/runs/${run.id}`} key={run.id}>
                  <span className="recent-run-icon" aria-hidden="true">DX</span>
                  <span className="recent-run-main">
                    <b title={run.filename}>{run.filename}</b>
                    <small>{run.category} · {formatTime(run.created)}</small>
                  </span>
                  <RunStatus run={run} />
                </Link>
              ))}
            </div>
          ) : (
            <div className="activity-empty">
              <span className="activity-empty-mark" aria-hidden="true">⌁</span>
              <b>No inspections yet</b>
              <span>Upload a drawing to create your first inspection record.</span>
            </div>
          )}
          <div className="activity-footnote">
            <span className="status-led" /> Inspection results are stored in the local workspace.
          </div>
        </aside>
      </div>

      {busy && (
        <div className="busy on" role="status" aria-live="polite">
          <div className="box">
            <div className="spin" />
            <b>Analysing drawing...</b>
            <div className="hint">Images and scanned PDFs use OCR and can take up to a minute.</div>
          </div>
        </div>
      )}
    </div>
  );
}
