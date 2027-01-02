
import { useCallback, useEffect, useMemo, useState } from "react";
import { api } from "../api.js";
import { useToast } from "../components/Toast.jsx";
import { Pill } from "../components/ui.jsx";
import { useAuth } from "../components/AuthContext.jsx";

export default function History() {
  const toast = useToast();
  const { account } = useAuth();
  const isAdmin = account?.role === "admin";

  const [meta, setMeta] = useState(null);
  const [items, setItems] = useState(null);
  const [file, setFile] = useState(null);
  const [drawingId, setDrawingId] = useState("");
  const [category, setCategory] = useState("bracket");
  const [search, setSearch] = useState("");
  const [filterCategory, setFilterCategory] = useState("all");
  const [busy, setBusy] = useState(false);

  const load = useCallback(
    () => api.history().then(setItems).catch((e) => toast(e.message, "err")),
    [toast]
  );

  useEffect(() => {
    api.meta().then(setMeta).catch(() => {});
    load();
  }, [load]);

  async function add(event) {
    event.preventDefault();

    if (!file) {
      toast("Please select a DXF file", "err");
      return;
    }

    setBusy(true);

    try {
      await api.addHistory(file, drawingId.trim(), category);

      toast(`${drawingId.trim()} added to approved library`);

      setFile(null);
      setDrawingId("");
      event.target.reset();

      await load();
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
      toast(`${id} removed`);
      await load();
    } catch (e) {
      toast(e.message, "err");
    }
  }

  const categories = meta?.categories || [];

  const categoryName = (id) =>
    categories.find((c) => c.id === id)?.label || id;

  const categoryCounts = useMemo(() => {
    const counts = {};

    (items || []).forEach((item) => {
      counts[item.category] = (counts[item.category] || 0) + 1;
    });

    return counts;
  }, [items]);

  const filteredItems = useMemo(() => {
    return (items || []).filter((item) => {
      const matchesSearch = item.id
        .toLowerCase()
        .includes(search.trim().toLowerCase());

      const matchesCategory =
        filterCategory === "all" || item.category === filterCategory;

      return matchesSearch && matchesCategory;
    });
  }, [items, search, filterCategory]);

  return (
    <div>
      <div style={{ marginBottom: 26 }}>
        <div style={{ color: "var(--muted)", fontSize: 12, fontWeight: 700, letterSpacing: 1.5 }}>
          DRAWING MANAGEMENT
        </div>

        <h1 style={{ marginBottom: 8 }}>Approved Drawing Library</h1>

        <p className="lead">
          Manage your trusted engineering drawings. These approved references
          help compare future drawings and identify possible differences.
        </p>
      </div>

      {/* SUMMARY */}
      <div
        style={{
          display: "grid",
          gridTemplateColumns: "repeat(auto-fit, minmax(180px, 1fr))",
          gap: 14,
          marginBottom: 26,
        }}
      >
        <div className="card">
          <div className="hint">TOTAL DRAWINGS</div>
          <div style={{ fontSize: 30, fontWeight: 800, marginTop: 8 }}>
            {items?.length ?? "—"}
          </div>
          <div className="hint">Approved references</div>
        </div>

        <div className="card">
          <div className="hint">CATEGORIES USED</div>
          <div style={{ fontSize: 30, fontWeight: 800, marginTop: 8 }}>
            {Object.keys(categoryCounts).length}
          </div>
          <div className="hint">Categories with drawings</div>
        </div>

        <div className="card">
          <div className="hint">LIBRARY STATUS</div>
          <div style={{ marginTop: 12 }}>
            <Pill tone="ok">
              {items?.length ? "Active library" : "Empty library"}
            </Pill>
          </div>
          <div className="hint" style={{ marginTop: 8 }}>
            Reference collection
          </div>
        </div>
      </div>

      {/* ADD DRAWING */}
      {isAdmin && (
      <form className="card" onSubmit={add} style={{ marginBottom: 28 }}>
        <div style={{ marginBottom: 18 }}>
          <h2 style={{ marginBottom: 5 }}>Add approved drawing</h2>
          <p className="hint">
            Upload a reviewed and released DXF drawing to your reference library.
          </p>
        </div>

        <div
          style={{
            display: "grid",
            gridTemplateColumns: "repeat(auto-fit, minmax(210px, 1fr))",
            gap: 16,
          }}
        >
          <div>
            <label className="hint">DXF FILE</label>
            <input
              type="file"
              accept=".dxf"
              required
              onChange={(e) => setFile(e.target.files[0] || null)}
              style={{ width: "100%", marginTop: 8 }}
            />
            {file && (
              <div className="hint" style={{ marginTop: 7 }}>
                Selected: {file.name}
              </div>
            )}
          </div>

          <div>
            <label className="hint">DRAWING ID</label>
            <input
              value={drawingId}
              onChange={(e) => setDrawingId(e.target.value)}
              placeholder="e.g. BRK-001"
              required
              style={{ width: "100%", marginTop: 8 }}
            />
          </div>

          <div>
            <label className="hint">CATEGORY</label>
            <select
              value={category}
              onChange={(e) => setCategory(e.target.value)}
              style={{ width: "100%", marginTop: 8 }}
            >
              {categories.map((c) => (
                <option key={c.id} value={c.id}>
                  {c.label}
                </option>
              ))}
            </select>
          </div>
        </div>

        <div style={{ marginTop: 20 }}>
          <button className="btn primary" disabled={busy || !file}>
            {busy ? "Adding drawing..." : "+ Add to approved library"}
          </button>
        </div>
      </form>
      )}

      {/* LIBRARY */}
      <div style={{ marginBottom: 14 }}>
        <h2 style={{ marginBottom: 5 }}>Your drawing library</h2>
        <p className="hint">
          Browse and search shared approved drawings.
          {isAdmin && " You can also manage approved references."}
        </p>
      </div>

      {items && items.length > 0 && (
        <>
          {/* CATEGORY COUNTS */}
          <div
            style={{
              display: "flex",
              flexWrap: "wrap",
              gap: 9,
              marginBottom: 18,
            }}
          >
            {Object.entries(categoryCounts).map(([id, count]) => (
              <div
                key={id}
                className="card"
                style={{ padding: "10px 14px", minWidth: 110 }}
              >
                <div className="hint">{categoryName(id)}</div>
                <strong style={{ fontSize: 19 }}>{count}</strong>
              </div>
            ))}
          </div>

          {/* SEARCH AND FILTER */}
          <div
            className="card"
            style={{
              display: "grid",
              gridTemplateColumns: "repeat(auto-fit, minmax(200px, 1fr))",
              gap: 14,
              marginBottom: 16,
            }}
          >
            <div>
              <label className="hint">SEARCH DRAWING</label>
              <input
                value={search}
                onChange={(e) => setSearch(e.target.value)}
                placeholder="Search by drawing ID..."
                style={{ width: "100%", marginTop: 7 }}
              />
            </div>

            <div>
              <label className="hint">FILTER CATEGORY</label>
              <select
                value={filterCategory}
                onChange={(e) => setFilterCategory(e.target.value)}
                style={{ width: "100%", marginTop: 7 }}
              >
                <option value="all">All categories</option>
                {categories.map((c) => (
                  <option key={c.id} value={c.id}>
                    {c.label}
                  </option>
                ))}
              </select>
            </div>
          </div>

          {/* DRAWING TABLE */}
          <div className="card scroll-x" style={{ padding: 6 }}>
            <div style={{ padding: "12px 14px" }}>
              <strong>Approved drawings</strong>
              <span className="hint" style={{ marginLeft: 10 }}>
                {filteredItems.length} of {items.length} drawings
              </span>
            </div>

            {filteredItems.length > 0 ? (
              <table>
                <thead>
                  <tr>
                    <th>Drawing ID</th>
                    <th>Category</th>
                    <th>Status</th>
                    {isAdmin && <th>Action</th>}
                  </tr>
                </thead>

                <tbody>
                  {filteredItems.map((d) => (
                    <tr key={d.id}>
                      <td><strong>{d.id}</strong></td>
                      <td><Pill>{categoryName(d.category)}</Pill></td>
                      <td><Pill tone="ok">Approved</Pill></td>
                      <td>
                        {isAdmin && (
                          <td>
                            <button
                            type="button"
                            className="btn sm danger"
                            onClick={() => remove(d.id)}
                            >
                              Remove
                            </button>
                          </td>
                        )}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            ) : (
              <div className="empty" style={{ padding: 25 }}>
                No drawings match your search or selected category.
              </div>
            )}
          </div>
        </>
      )}

      {/* EMPTY LIBRARY */}
      {items && items.length === 0 && (
        <div className="card empty" style={{ padding: 35, textAlign: "center" }}>
          <div style={{ fontSize: 38, marginBottom: 12 }}>📁</div>
          <h2>Your library is empty</h2>
          <p>
            No approved drawings have been added yet.
          </p>
          <p className="hint">
            Add reviewed DXF drawings above to start building your reference library.
            History comparison may require at least 3 similar approved drawings.
          </p>
        </div>
      )}
    </div>
  );
}
