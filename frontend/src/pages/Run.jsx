import { useCallback, useEffect, useMemo, useState } from "react";
import { Link, useParams } from "react-router-dom";
import { api, formatTime } from "../api.js";
import FindingCard from "../components/FindingCard.jsx";
import Preview from "../components/Preview.jsx";
import ScreeningPanel from "../components/ScreeningPanel.jsx";
import SignOff from "../components/SignOff.jsx";
import { useToast } from "../components/Toast.jsx";
import { Pill } from "../components/ui.jsx";

const SOURCE_LABEL = { dxf: "DXF", pdf: "PDF", image: "Image (OCR)" };
const FILTERS = [["all", "All findings"], ["ERROR", "Errors"], ["WARNING", "Warnings"], ["SUGGESTION", "Suggestions"], ["open", "Open only"]];
const OUTCOME_STATUSES = [
  ["passed", "Passed"],
  ["failed", "Failed"],
  ["not_applicable", "Not applicable"],
  ["skipped", "Skipped"],
  ["unsupported", "Unsupported"],
];

function displayOcrText(value) {
  return typeof value === "string"
    ? value.replaceAll("\u00C3\u02DC", "\u00D8")
    : value;
}

export default function Run() {
  const { id } = useParams();
  const toast = useToast();
  const [run, setRun] = useState(null);
  const [error, setError] = useState("");
  const [selected, setSelected] = useState(null);
  const [filter, setFilter] = useState("all");
  const [search, setSearch] = useState("");
  const [auditHistory, setAuditHistory] = useState([]);
  const [auditLoading, setAuditLoading] = useState(false);
  const [auditError, setAuditError] = useState("");
  const [auditReviewer, setAuditReviewer] = useState("all");
  const [auditFindingSearch, setAuditFindingSearch] = useState("");
  const [auditStatus, setAuditStatus] = useState("all");
  const [auditSort, setAuditSort] = useState("newest");
  const pdfPageUrl = useCallback(
    (page) => api.pdfPageUrl(run?.id, page),
    [run?.id]
  );

  const load = useCallback(async () => {
    try {
      setRun(await api.run(id));
    } catch (e) {
      setError(e.message);
    }
  }, [id]);
  const loadAudit = useCallback(async () => {
    setAuditLoading(true);
    setAuditError("");

    try {
      const result = await api.getAuditHistory(id);
      setAuditHistory(
        Array.isArray(result.history) ? result.history : []
      );
    } catch (e) {
      setAuditError(e.message);
    } finally {
      setAuditLoading(false);
    }
  }, [id]);

  useEffect(() => { setRun(null); setError(""); setSelected(null); load(); }, [load]);
  useEffect(() => {
    setAuditHistory([]);
    loadAudit();
  }, [loadAudit]);

  const imageBlocked = !!run && run.source_type === "image" && run.validation.status !== "likely_drawing";
  const isCadInspection = !!run && run.image_kind === "cad_inspection";
  const auditReviewers = useMemo(
    () => [...new Set(
      auditHistory
      .map((entry) => entry.reviewer?.trim())
      .filter(Boolean)
    )].sort((a, b) => a.localeCompare(b)),
    [auditHistory]
  );
  
  const filteredAudit = useMemo(() => {
  const needle = auditFindingSearch.trim().toLowerCase();
  return [...auditHistory]
    .filter((entry) => {
      const matchesReviewer =
        auditReviewer === "all" ||
        entry.reviewer === auditReviewer;

      const matchesFinding =
        !needle ||
        (entry.finding_id || "").toLowerCase().includes(needle);

      const change = `${entry.previous_status} ${entry.new_status}`;

      const matchesStatus =
        auditStatus === "all" ||
        change === auditStatus;

      return matchesReviewer && matchesFinding && matchesStatus;
    })
    .sort((a, b) =>
      auditSort === "newest"
        ? b.changed_at - a.changed_at
        : a.changed_at - b.changed_at
    );
}, [auditHistory, auditReviewer, auditFindingSearch, auditStatus, auditSort]);
  const visible = useMemo(() => {
    if (!run) return [];
    const needle = search.trim().toLowerCase();
    return run.findings.map((f, i) => [f, i]).filter(([f]) => {
      const matchesFilter = filter === "all"
        || (filter === "open" ? f.status === "open" : f.severity === filter);
      const matchesSearch = !needle || [
        f.code, f.title, f.message, f.evidence, f.suggested_verification, f.status,
      ].some((value) => String(value || "").toLowerCase().includes(needle));
      return matchesFilter && matchesSearch;
    });
  }, [run, filter, search]);

  const findingGroups = useMemo(() => {
    const groups = [];
    let dimensionGroup = null;

    for (const item of visible) {
      const [finding] = item;

      if (finding.code === "AI001" || finding.code === "AI003") {
        if (!dimensionGroup) {
          dimensionGroup = { type: "dimensions", items: [] };
          groups.push(dimensionGroup);
        }
        dimensionGroup.items.push(item);
      } else {
        groups.push({ type: "single", item });
      }
    }

    return groups;
  }, [visible]);

  async function setStatus(findingId, status, note, reviewer) {
    try {
      const { finding, counts } = await api.setStatus(
        run.id,
        findingId,
        status,
        note,
        reviewer
      );

      setRun((current) => ({
        ...current,
        counts,
        findings: current.findings.map((f) =>
          f.finding_id === findingId ? finding : f
        ),
      }));
      await loadAudit();
    } catch (e) {
      toast(e.message, "err");
    }
  }

  async function signOff(engineer) {
    try {
      await api.signOff(run.id, engineer);
      toast("Drawing signed off");
      await load();
    } catch (e) {
      toast(e.message, "err");
    }
  }

  async function confirmDrawing(engineer) {
    try {
      await api.confirmDrawing(run.id, engineer);
      toast("Image confirmed. Full analysis finished.");
      setSelected(null);
      await load();
    } catch (e) {
      toast(e.message, "err");
    }
  }

  const choose = (index) => {
    setSelected(index);
    document.getElementById("drawing-preview")?.scrollIntoView({ block: "start", behavior: "smooth" });
  };
  const chooseFromPreview = (index) => {
    setSelected(index);
    document.getElementById(`f${index}`)?.scrollIntoView({ block: "center", behavior: "smooth" });
  };

  if (error) {
    return (
      <div className="card errbox">
        <h1>Run not available</h1>
        <p className="lead">{error}</p>
        <Link className="btn primary" to="/runs">Back to runs</Link>
      </div>
    );
  }
  if (!run) return <div className="card empty">Loading...</div>;

  const c = run.counts;
  const unresolved = Math.max(0, c.total - c.resolved);
  const statePill = run.signoff ? <Pill tone="ok">Signed off</Pill>
    : unresolved ? <Pill tone={c.errors ? "err" : "warn"}>Not ready: {unresolved} unresolved finding{unresolved > 1 ? "s" : ""}</Pill>
    : imageBlocked ? <Pill tone="err">Manual review required</Pill>
    : <Pill tone="warn">Ready for sign-off</Pill>;
  const info = run.image;
  const datumReferences = run.datum_references || info?.datum_references || [];
  const otherNotes = (run.notes || []).filter((n) => !n.startsWith("Image validation:"));

  return (
    <>
      <div className="runhead">
        <div className="runhead-main">
          <div className="eyebrow">INSPECTION REPORT</div>
          <h1>{run.filename}</h1>
          <div className="runhead-meta">
            <Pill>{run.category}</Pill>
            <Pill tone="gray">{SOURCE_LABEL[run.source_type] || run.source_type}</Pill>
            {statePill}
          </div>
        </div>
        <a className="btn report-download" href={api.reportUrl(run.id)} download>
          <span className="download-icon" aria-hidden="true">↓</span> Download PDF
        </a>
      </div>

      {run.source_type === "image" && run.validation.status !== "not_checked" && (
        <ScreeningPanel run={run} imageBlocked={imageBlocked} isCad={isCadInspection} onConfirm={confirmDrawing} />
      )}

      <div className="stats">
        <div className="stat err"><div className="n">{c.errors}</div><div className="l">Open errors</div></div>
        <div className="stat warn"><div className="n">{c.warnings}</div><div className="l">Open warnings</div></div>
        <div className="stat info"><div className="n">{c.suggestions}</div><div className="l">Open suggestions</div></div>
        <div className="stat stat-reviewed">
          <div className="stat-reviewed-head"><span>FINDINGS REVIEWED</span><b>{c.resolved}<small> / {c.total}</small></b></div>
          <div className="progress"><i style={{ width: `${c.total ? (c.resolved / c.total) * 100 : 100}%` }} /></div>
          <div className="l">{c.total ? `${unresolved} unresolved finding${unresolved === 1 ? "" : "s"}` : "No findings generated"}</div>
        </div>
      </div>

      <CheckOutcomeLedger ledger={run.check_outcomes} />
      <HistoricalSimilarity matches={run.history_matches} />

<section className="card audit-panel" style={{ marginBottom: 18 }}>
  <div className="findings-panel-heading">
    <div>
      <div className="eyebrow">REVIEW RECORD</div>
      <h2>Review Audit History</h2>
      <p className="hint">
        Recorded changes to finding review decisions.
      </p>
    </div>

    <button
      className="btn"
      type="button"
      onClick={loadAudit}
      disabled={auditLoading}
    >
      {auditLoading ? "Loading..." : "Refresh"}
    </button>
  </div>

  {auditError && (
    <p className="hint" role="alert">
      Could not load audit history: {auditError}
    </p>
  )}

  {!auditError && auditHistory.length === 0 && !auditLoading && (
    <div className="empty">
      No review changes recorded yet.
    </div>
  )}
   
  <div className="audit-filters">
  <input
    value={auditFindingSearch}
    onChange={(e) => setAuditFindingSearch(e.target.value)}
    placeholder="Search Finding ID..."
    aria-label="Search audit by finding ID"
  />

  <select
    value={auditReviewer}
    onChange={(e) => setAuditReviewer(e.target.value)}
    aria-label="Filter by reviewer"
  >
    <option value="all">All reviewers</option>
    {auditReviewers.map((reviewer) => (
      <option key={reviewer} value={reviewer}>
        {reviewer}
      </option>
    ))}
  </select>

  <select
    value={auditStatus}
    onChange={(e) => setAuditStatus(e.target.value)}
    aria-label="Filter by status change"
  >
    <option value="all">All status changes</option>
    <option value="open accepted">Open → Accepted</option>
    <option value="open rejected">Open → Rejected</option>
    <option value="open corrected">Open → Corrected</option>
    <option value="accepted open">Accepted → Open</option>
    <option value="rejected open">Rejected → Open</option>
    <option value="corrected open">Corrected → Open</option>
  </select>

  <select
    value={auditSort}
    onChange={(e) => setAuditSort(e.target.value)}
    aria-label="Sort audit history"
  >
    <option value="newest">Newest first</option>
    <option value="oldest">Oldest first</option>
  </select>

  <button
    className="btn"
    type="button"
    onClick={() => {
      setAuditFindingSearch("");
      setAuditReviewer("all");
      setAuditStatus("all");
      setAuditSort("newest");
    }}
  >
    Clear filters
  </button>
</div>

<p className="audit-record-count">
  Showing {filteredAudit.length} of {auditHistory.length} audit records.
</p>

  {filteredAudit.length > 0 && (
    <div className="scroll-x">
      <table>
        <thead>
          <tr>
            <th>Finding ID</th>
            <th>Status change</th>
            <th>Reviewer</th>
            <th>Note</th>
            <th>Date and time</th>
          </tr>
        </thead>
        <tbody>
          {filteredAudit.map((entry, index) => (
            <tr key={`${entry.finding_id}-${entry.changed_at}-${index}`}>
              <td>
                <code>{entry.finding_id}</code>
              </td>
              <td>
                <span className="outcome-badge">
                  {(entry.previous_status || "unknown").replaceAll("_", " ")}
                  {" → "}
                  {(entry.new_status || "unknown").replaceAll("_", " ")}
                </span>
              </td>
              <td>{entry.reviewer || "Not specified"}</td>
              <td>{entry.note || "—"}</td>
              <td>{formatTime(entry.changed_at) || "—"}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  )}
</section>

      <div className="layout">
        <Preview
          preview={run.preview}
          image={info}
          selected={selected}
          selectedFinding={selected === null ? null : run.findings[selected]}
          pdfPageUrl={pdfPageUrl}
          onSelect={chooseFromPreview}
        />
        <section className="findings-column">
          <div className="findings-panel-heading">
            <div><div className="eyebrow">REVIEW QUEUE</div><h2>Inspection findings</h2></div>
            <Pill tone="gray">{c.total} total</Pill>
          </div>
          {datumReferences.length > 0 && (
            <section className="card" aria-labelledby="datum-reference-heading">
              <h3 id="datum-reference-heading">Datum references</h3>
              <div className="scroll-x">
                <table>
                  <thead>
                    <tr><th>Label</th><th>Role</th><th>Modifier</th><th>Source</th><th>Relationship</th><th>Target entity</th><th>Evidence</th></tr>
                  </thead>
                  <tbody>
                    {datumReferences.map((reference, index) => (
                      <tr key={`${reference.role}-${reference.label}-${index}`}>
                        <td>{reference.label}</td>
                        <td>{String(reference.role || "").replaceAll("_", " ")}</td>
                        <td>{reference.modifier || "—"}</td>
                        <td>{reference.source}</td>
                        <td>{String(reference.relationship_status || "unlinked").replace(/_/g, " ")}</td>
                        <td>{reference.target_entity_handle || reference.target_candidates?.join(", ") || "Not resolved"}{reference.target_entity_type ? ` (${reference.target_entity_type})` : ""}</td>
                        <td>{reference.relationship_evidence || "No explicit leader relationship found."}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
              <p className="hint">Explicit DXF leader links are relationship candidates, not confirmed constraints. Verify every reference and target in the source drawing; OCR-only references remain unlinked.</p>
            </section>
          )}
          <label className="search-field finding-search">
            <span className="search-icon" aria-hidden="true">⌕</span>
            <input aria-label="Search findings" value={search} onChange={(e) => setSearch(e.target.value)}
                   placeholder="Search code, finding, evidence..." />
            {search && <button type="button" aria-label="Clear finding search" onClick={() => setSearch("")}>×</button>}
          </label>
          <div className="tabs" role="group" aria-label="Filter findings">
            {FILTERS.map(([key, label]) => {
              const count = key === "all" ? c.total
                : key === "open" ? run.findings.filter((finding) => finding.status === "open").length
                  : run.findings.filter((finding) => finding.severity === key).length;
              return (
                <button key={key} className={`tab${filter === key ? " on" : ""}`}
                        aria-pressed={filter === key} onClick={() => setFilter(key)}>
                  {label}<span>{count}</span>
                </button>
              );
            })}
          </div>
          <div className="results-count">Showing {visible.length} of {c.total} findings</div>
          {run.findings.length === 0 && <div className="card empty">No issues found. Nice work.</div>}
          {findingGroups.map((group, groupIndex) => (
            group.type === "dimensions" ? (
              <section className="dimension-review-group" key={`dimensions-${groupIndex}`}>
                <div className="dimension-review-heading">
                  <div>
                    <h3>Detected dimensions</h3>
                    <p className="hint">
                      OCR-extracted dimension readings requiring engineering verification.
                      These values are not automatically approved.
                    </p>
                  </div>
                  <Pill tone="gray">{group.items.length} candidates</Pill>
                </div>
                {group.items.map(([finding, index]) => (
                  <FindingCard key={index} finding={finding} index={index} selected={selected === index}
                               onSelect={choose} onStatus={setStatus} />
                ))}
              </section>
            ) : (
              <FindingCard key={group.item[1]} finding={group.item[0]} index={group.item[1]}
                           selected={selected === group.item[1]} onSelect={choose} onStatus={setStatus} />
            )
          ))}
          {run.findings.length > 0 && visible.length === 0 && (
            <div className="card empty filter-empty">
              <b>No findings match this view.</b>
              <span>Try a different filter or search phrase.</span>
              {(filter !== "all" || search) && (
                <button className="link-btn" onClick={() => { setFilter("all"); setSearch(""); }}>Reset filters</button>
              )}
            </div>
          )}

          {isCadInspection ? (
            <div className="card" style={{ marginTop: 16 }}>
              <h2>CAD inspection manual review</h2>
              <p>
                This engineering-positive screenshot is routed for dedicated CAD
                inspection. It is not treated as a conventional 2D drawing, and
                no 2D drawing checks or sign-off were performed.
              </p>
            </div>
          ) : (
            <div className="card" style={{ marginTop: 16 }}>
              <h2>Title block</h2>
              <dl className="kv">
                {Object.keys(run.title_block).length === 0 && (<><dt>Title block</dt><dd><Pill tone="warn">not detected</Pill></dd></>)}
                {Object.entries(run.title_block).map(([key, value]) => (
                  <Row key={key} label={key.replace("_", " ")} value={value || <Pill tone="err">missing</Pill>} />
                ))}
              </dl>
              <h3>Report details</h3>
              <dl className="kv">
                <Row label="Category" value={run.category} />
                <Row label="Input" value={SOURCE_LABEL[run.source_type] || run.source_type} />
                <Row label="Units" value={run.units} />
                <Row label="Approved refs" value={run.n_refs} />
              </dl>
              {otherNotes.map((n) => <div className="hint" key={n}>{n}</div>)}
              <SignOff
                run={run}
                blockedByImage={imageBlocked}
                imageKind={run.image_kind}
                onSignOff={signOff}
              />
            </div>
          )}
        </section>
      </div>

      {info && !isCadInspection && !imageBlocked && (
        <div className="card" style={{ marginTop: 18 }}>
          <details className="ocr-raw">
            <summary>OCR extracted text ({info.ocr_text.length} items)</summary>
            {info.ocr_text.length === 0 ? <div className="hint">No text detected in image.</div> : (
              <ul className="ocr-list">{info.ocr_text.map((t, i) => <li key={i}>{displayOcrText(t.text)}</li>)}</ul>
            )}
          </details>
          <h3>Dimension candidates</h3>
          {info.dimensions.length === 0 ? <div className="hint">No dimension-like values detected.</div> : (
            <div className="scroll-x">
              <table>
                <thead><tr><th>Original OCR text</th><th>Nominal text</th><th>Tolerance</th><th>Unit</th><th>Type</th><th>OCR confidence</th><th>Review</th></tr></thead>
                <tbody>
                  {info.dimensions.map((d, i) => (
                    <tr key={i}>
                      <td>{d.raw}</td><td>{d.value_text ?? d.value}</td>
                      <td>{[
                        d.tolerance_upper == null ? null : `+${d.tolerance_upper}`,
                        d.tolerance_lower == null ? null : `${d.tolerance_lower}`,
                      ].filter(Boolean).join(" / ") || "—"}</td>
                      <td>{d.unit || "unspecified"}</td>
                      <td>
                        {d.type}
                        {/\b(CSK|COUNTERSINK|COUNTER SINK)\b/i.test(d.raw || "") && " · Countersink callout"}
                        {/\b(CBORE|COUNTER BORE)\b/i.test(d.raw || "") && " · Counterbore callout"}
                        {/\b(SFACE|SPOTFACE)\b/i.test(d.raw || "") && " · Spotface callout"}
                      </td>
                      <td>{d.confidence == null ? "n/a" : d.confidence.toFixed(2)}</td>
                      <td>{d.review_required ? "Manual review required" : "Candidate — verify"}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
          {Object.keys(info.geometry).length > 0 && (
            <div className="hint">
              Image geometry candidates (pixel-based, uncalibrated, not exact measurements):{" "}
              {Object.entries(info.geometry).map(([k, v]) => `${v} ${k.replace("_", " ")}`).join(", ")}.
              OCR confidence measures text recognition, not engineering correctness.
            </div>
          )}
        </div>
      )}
    </>
  );
}

function HistoricalSimilarity({ matches }) {
  if (!Array.isArray(matches)) return null;

  const signalValue = (value) =>
    value == null ? "Not compared" : Number(value).toFixed(5);

  return (
    <section className="card" style={{ marginBottom: 18 }}>
      <div className="eyebrow">LOCAL APPROVED REFERENCES</div>
      <h2>Historical similarity</h2>

      <p className="hint">
        These heuristic scores rank retrieval candidates only. They are not
        confidence values, proof of correctness, or drawing approval; all
        differences need engineering review.
      </p>

      {matches.length === 0 ? (
        <div className="hint">
          No approved references met the similarity filters.
        </div>
      ) : (
        <div className="scroll-x">
          <table>
            <thead>
              <tr>
                <th>Approved reference</th>
                <th>Heuristic score</th>
                <th>Size difference</th>
                <th>Circular layout difference</th>
                <th>Dimension pattern difference</th>
              </tr>
            </thead>

            <tbody>
              {matches.map((match) => (
                <tr key={match.id}>
                  <td>{match.id}</td>
                  <td>{Number(match.score).toFixed(1)} / 100</td>
                  <td>
                    {signalValue(match.signals?.size_relative_difference)}
                  </td>
                  <td>
                    {signalValue(match.signals?.circle_layout_difference)}
                  </td>
                  <td>
                    {signalValue(match.signals?.dimension_pattern_difference)}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      <p className="hint">
        Lower component differences rank closer. The combined heuristic score
        is 100 / (1 + total difference).
      </p>
    </section>
  );
}

function CheckOutcomeLedger({ ledger }) {
  if (!ledger) {
    return (
      <section
        className="check-outcomes check-outcomes-unavailable"
        aria-label="Check outcomes"
      >
        <div>
          <div className="eyebrow">CHECK OUTCOMES</div>
          <h2>Rule execution ledger unavailable</h2>
          <p>
            This run predates outcome tracking. No pass, fail, or skipped states
            are inferred.
          </p>
        </div>
      </section>
    );
  }

  const summary = ledger.summary || {};
  const checks = Array.isArray(ledger.checks) ? ledger.checks : [];

  return (
    <section className="check-outcomes" aria-label="Check outcomes">
      <div className="check-outcomes-heading">
        <div>
          <div className="eyebrow">CHECK OUTCOMES</div>
          <h2>Rule execution ledger</h2>
          <p>
            Pass/fail outcomes are separate from finding review decisions.
          </p>
        </div>

        <span className="check-outcomes-total">
          {summary.total || 0} checks tracked
        </span>
      </div>

      <div className="check-outcomes-summary">
        {OUTCOME_STATUSES.map(([key, label]) => (
          <div
            className={`outcome-count outcome-${key}`}
            key={key}
          >
            <b>{summary[key] || 0}</b>
            <span>{label}</span>
          </div>
        ))}
      </div>

      <details className="check-outcomes-details">
        <summary>
          View check register <span>{checks.length} rules</span>
        </summary>

        <div className="scroll-x">
          <table>
            <thead>
              <tr>
                <th>Rule</th>
                <th>Check</th>
                <th>Outcome</th>
                <th>Findings</th>
                <th>Coverage note</th>
              </tr>
            </thead>

            <tbody>
              {checks.map((check) => (
                <tr key={check.code}>
                  <td>{check.code}</td>
                  <td>{check.name}</td>
                  <td>
                    <Pill tone="gray">
                      {check.outcome || "Unknown"}
                    </Pill>
                  </td>
                  <td>{check.findings_count ?? 0}</td>
                  <td>{check.coverage_note || "—"}</td>
                </tr>
              ))}

              {checks.length === 0 && (
                <tr>
                  <td colSpan={5}>
                    No check details available.
                  </td>
                </tr>
              )}
            </tbody>
          </table>
        </div>
      </details>
    </section>
  );
}


const Row = ({ label, value }) => (
  <>
    <dt style={{ textTransform: "capitalize" }}>{label}</dt>
    <dd>{value}</dd>
  </>
);
