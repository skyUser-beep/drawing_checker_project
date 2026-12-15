import { useCallback, useEffect, useState } from "react";
import { api } from "../api.js";
import { useToast } from "../components/Toast.jsx";
import { Pill } from "../components/ui.jsx";

export default function History() {
  const toast = useToast();
  const [meta, setMeta] = useState(null);
  const [items, setItems] = useState(null);
  const [file, setFile] = useState(null);
  const [drawingId, setDrawingId] = useState("");
  const [category, setCategory] = useState("bracket");
  const [busy, setBusy] = useState(false);

  const load = useCallback(() => api.history().then(setItems).catch((e) => toast(e.message, "err")), [toast]);
  useEffect(() => {
    api.meta().then(setMeta).catch(() => {});
    load();
  }, [load]);

  async function add(event) {
    event.preventDefault();
    setBusy(true);
    try {
      await api.addHistory(file, drawingId.trim(), category);
      toast(`${drawingId.trim()} added`);
      setFile(null);
      setDrawingId("");
      event.target.reset();
      load();
    } catch (e) {
      toast(e.message, "err");
    } finally {
      setBusy(false);
    }
  }

  async function remove(id) {
    if (!window.confirm(`Remove ${id} from the approved library?`)) return;
    try {
      await api.deleteHistory(id);
      load();
    } catch (e) {
      toast(e.message, "err");
    }
  }

  return (
    <>
      <h1>Approved drawings</h1>
      <p className="lead">
        Drawings you trust. New drawings are compared against these. Only add drawings that were reviewed and
        released.
      </p>
      <form className="card" onSubmit={add}>
        <h2>Add an approved drawing (DXF)</h2>
        <div className="hform">
          <div><label className="hint">DXF file</label>
            <input type="file" accept=".dxf" required onChange={(e) => setFile(e.target.files[0])} /></div>
          <div><label className="hint">Drawing ID</label>
            <input value={drawingId} onChange={(e) => setDrawingId(e.target.value)} placeholder="e.g. BRK-001" required /></div>
          <div><label className="hint">Category</label>
            <select value={category} onChange={(e) => setCategory(e.target.value)}>
              {(meta?.categories || []).map((c) => <option key={c.id} value={c.id}>{c.label}</option>)}
            </select></div>
        </div>
        <button className="btn primary" style={{ marginTop: 14 }} disabled={busy || !file}>
          {busy ? "Adding..." : "Add as approved"}
        </button>
      </form>

      <h3>Library ({items?.length ?? 0})</h3>
      {items && items.length === 0 ? (
        <div className="card empty">
          No approved drawings yet. The history comparison needs at least 3 similar ones.
        </div>
      ) : (
        <div className="card scroll-x" style={{ padding: 6 }}>
          <table>
            <thead><tr><th>Drawing ID</th><th>Category</th><th>Status</th><th /></tr></thead>
            <tbody>
              {(items || []).map((d) => (
                <tr key={d.id}>
                  <td><b>{d.id}</b></td>
                  <td><Pill>{d.category}</Pill></td>
                  <td><Pill tone="ok">approved</Pill></td>
                  <td><button className="btn sm danger" onClick={() => remove(d.id)}>Remove</button></td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </>
  );
}
