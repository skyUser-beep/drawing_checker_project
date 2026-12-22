import { useEffect, useRef, useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { api, formatTime } from "../api.js";
import { useToast } from "../components/Toast.jsx";
import { Pill, RunStatus } from "../components/ui.jsx";

const UploadIcon = () => (
  <svg className="dz-icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.6"
       strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
    <path d="M12 16V4m0 0l-4 4m4-4l4 4" />
    <path d="M4 15v3a2 2 0 002 2h12a2 2 0 002-2v-3" />
  </svg>
);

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
    api.runs().then((runs) => setRecent(runs.slice(0, 5))).catch(() => {});
  }, []);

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
    <div className="narrow" style={{ margin: "0 auto" }}>
      <h1>Check a drawing before it goes to manufacturing</h1>
      <p className="lead">
        Upload a drawing and get a verification report with every finding located on the drawing. You review,
        you decide.
      </p>

      <form className="card" onSubmit={submit}>
        <label
          className={`dropzone${dragging ? " drag" : ""}`}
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
          <div className="dz-title">Drop your drawing here or <u>browse</u></div>
          <div className="dz-sub">
            DXF, DWG, PDF, JPG, PNG, TIFF. Geometry checks need a DXF; images and PDFs get title-block and notes
            checks.
          </div>
          {file && <div className="chosen">&#10003; {file.name} ({Math.max(1, Math.round(file.size / 1024))} KB)</div>}
        </label>

        <label className="hint" htmlFor="image-kind">Raster image workflow</label>
        <select id="image-kind" value={imageKind} onChange={(e) => setImageKind(e.target.value)}>
          <option value="drawing">2D engineering drawing</option>
          <option value="cad_inspection">3D CAD inspection (separate manual review)</option>
        </select>

        <label className="hint" htmlFor="previous-revision">Previous revision (optional, DXF only)</label>
        <input id="previous-revision" type="file" accept=".dxf"
               onChange={(e) => setPrevious(e.target.files[0] || null)} />
        <div className="hint">Adds what changed since that revision: dimensions, holes, notes, title block.</div>

        <h3>Part category</h3>
        <div className="cats">
          {(meta?.categories || []).map((c) => (
            <div className="cat" key={c.id}>
              <input type="radio" name="category" id={`c_${c.id}`} checked={category === c.id}
                     onChange={() => setCategory(c.id)} />
              <label htmlFor={`c_${c.id}`}><b>{c.label}</b><span>{c.desc}</span></label>
            </div>
          ))}
        </div>

        <label className="switch-row">
          <input type="checkbox" checked={useHistory} onChange={(e) => setUseHistory(e.target.checked)} />
          <div>
            <b>Compare with approved drawings</b>
            <small>Flags values that differ from similar approved parts (DXF only)</small>
          </div>
        </label>

        {error && <div className="alert err" style={{ marginTop: 16, marginBottom: 0 }}>{error}</div>}
        <button className="btn primary big" type="submit" disabled={busy}>
          {busy ? "Analysing..." : "Run verification"}
        </button>
      </form>

      {recent.length > 0 && (
        <>
          <h3>Recent runs</h3>
          <div className="card scroll-x" style={{ padding: 6 }}>
            <table>
              <tbody>
                {recent.map((run) => (
                  <tr key={run.id}>
                    <td><Link to={`/runs/${run.id}`}><b>{run.filename}</b></Link></td>
                    <td><Pill>{run.category}</Pill></td>
                    <td>{run.image_kind === "cad_inspection" && <Pill tone="gray">CAD inspection</Pill>}</td>
                    <td><RunStatus run={run} /></td>
                    <td style={{ color: "var(--muted)" }}>{formatTime(run.created)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </>
      )}

      {busy && (
        <div className="busy on">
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
