import { useCallback, useEffect, useMemo, useState } from "react";
import { Link, useParams } from "react-router-dom";
import { api } from "../api.js";
import FindingCard from "../components/FindingCard.jsx";
import Preview from "../components/Preview.jsx";
import ScreeningPanel from "../components/ScreeningPanel.jsx";
import SignOff from "../components/SignOff.jsx";
import { useToast } from "../components/Toast.jsx";
import { Pill } from "../components/ui.jsx";

const SOURCE_LABEL = { dxf: "DXF", pdf: "PDF", image: "Image (OCR)" };
const FILTERS = [["all", "All"], ["ERROR", "Errors"], ["WARNING", "Warnings"], ["SUGGESTION", "Suggestions"], ["open", "Open only"]];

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

  const load = useCallback(async () => {
    try {
      setRun(await api.run(id));
    } catch (e) {
      setError(e.message);
    }
  }, [id]);
  useEffect(() => { setRun(null); setError(""); setSelected(null); load(); }, [load]);

  const imageBlocked = !!run && run.source_type === "image" && run.validation.status !== "likely_drawing";
  const isCadInspection = !!run && run.image_kind === "cad_inspection";
  const visible = useMemo(() => {
    if (!run) return [];
    return run.findings.map((f, i) => [f, i]).filter(([f]) =>
      filter === "all" || (filter === "open" ? f.status === "open" : f.severity === filter));
  }, [run, filter]);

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

  async function setStatus(index, status, note) {
    try {
      const { finding, counts } = await api.setStatus(run.id, index, status, note);
      setRun((current) => ({
        ...current,
        counts,
        findings: current.findings.map((f, i) => (i === index ? finding : f)),
      }));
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
  const statePill = run.signoff ? <Pill tone="ok">Signed off</Pill>
    : c.errors ? <Pill tone="err">Not ready: {c.errors} open error{c.errors > 1 ? "s" : ""}</Pill>
    : imageBlocked ? <Pill tone="err">Manual review required</Pill>
    : <Pill tone="warn">Ready for sign-off</Pill>;
  const info = run.image;
  const otherNotes = (run.notes || []).filter((n) => !n.startsWith("Image validation:"));

  return (
    <>
      <div className="runhead">
        <h1>{run.filename}</h1>
        <Pill>{run.category}</Pill>
        <Pill tone="gray">{SOURCE_LABEL[run.source_type] || run.source_type}</Pill>
        {statePill}
        <a className="btn sm" href={api.reportUrl(run.id)} download>Download PDF</a>
      </div>

      {run.source_type === "image" && run.validation.status !== "not_checked" && (
        <ScreeningPanel run={run} imageBlocked={imageBlocked} isCad={isCadInspection} onConfirm={confirmDrawing} />
      )}

      <div className="stats">
        <div className="stat err"><div className="n">{c.errors}</div><div className="l">Open errors</div></div>
        <div className="stat warn"><div className="n">{c.warnings}</div><div className="l">Open warnings</div></div>
        <div className="stat info"><div className="n">{c.suggestions}</div><div className="l">Open suggestions</div></div>
        <div className="stat">
          <div className="n" style={{ fontSize: 18, padding: "6px 0" }}>{c.resolved} of {c.total} resolved</div>
          <div className="progress"><i style={{ width: `${c.total ? (c.resolved / c.total) * 100 : 100}%` }} /></div>
        </div>
      </div>

      <div className="layout">
        <Preview preview={run.preview} image={info} selected={selected} onSelect={choose} />
        <section>
          <div className="tabs">
            {FILTERS.map(([key, label]) => (
              <button key={key} className={`tab${filter === key ? " on" : ""}`} onClick={() => setFilter(key)}>
                {key === "all" ? `${label} (${c.total})` : label}
              </button>
            ))}
          </div>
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
                               onSelect={setSelected} onStatus={setStatus} />
                ))}
              </section>
            ) : (
              <FindingCard key={group.item[1]} finding={group.item[0]} index={group.item[1]}
                           selected={selected === group.item[1]} onSelect={setSelected} onStatus={setStatus} />
            )
          ))}
          {run.findings.length > 0 && visible.length === 0 && <div className="card empty">Nothing in this filter.</div>}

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
                <thead><tr><th>Raw text</th><th>Value</th><th>Unit</th><th>Type</th><th>OCR confidence</th></tr></thead>
                <tbody>
                  {info.dimensions.map((d, i) => (
                    <tr key={i}>
                      <td>{displayOcrText(d.raw)}</td><td>{d.value}</td><td>{d.unit || "unspecified"}</td><td>{d.type}</td>
                      <td>{d.confidence == null ? "n/a" : d.confidence.toFixed(2)}</td>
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

const Row = ({ label, value }) => (
  <>
    <dt style={{ textTransform: "capitalize" }}>{label}</dt>
    <dd>{value}</dd>
  </>
);
