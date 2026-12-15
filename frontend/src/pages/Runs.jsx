import { useCallback, useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { api, formatTime } from "../api.js";
import { useToast } from "../components/Toast.jsx";
import { Pill, RunStatus } from "../components/ui.jsx";

export default function Runs() {
  const toast = useToast();
  const [runs, setRuns] = useState(null);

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

  return (
    <>
      <h1>Runs</h1>
      <p className="lead">Every verification and its review status.</p>
      {runs === null ? (
        <div className="card empty">Loading...</div>
      ) : runs.length === 0 ? (
        <div className="card empty">No runs yet. <Link to="/">Verify your first drawing</Link>.</div>
      ) : (
        <div className="card scroll-x" style={{ padding: 6 }}>
          <table>
            <thead>
              <tr><th>Drawing</th><th>Category</th><th>Workflow</th><th>Open errors / warnings</th><th>Status</th><th>Checked</th><th /></tr>
            </thead>
            <tbody>
              {runs.map((run) => (
                <tr key={run.id}>
                  <td><Link to={`/runs/${run.id}`}><b>{run.filename}</b></Link></td>
                  <td><Pill>{run.category}</Pill></td>
                  <td>{run.image_kind === "cad_inspection" ? <Pill tone="gray">CAD inspection</Pill> : "2D drawing"}</td>
                  <td><Pill tone="err">{run.errors}</Pill> <Pill tone="warn">{run.warnings}</Pill></td>
                  <td><RunStatus run={run} /></td>
                  <td style={{ color: "var(--muted)" }}>{formatTime(run.created)}</td>
                  <td style={{ whiteSpace: "nowrap" }}>
                    <Link className="btn sm" to={`/runs/${run.id}`}>Open</Link>{" "}
                    <button className="btn sm danger" onClick={() => remove(run)}>Delete</button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </>
  );
}
