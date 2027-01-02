import { useEffect, useState } from "react";
import { api, formatTime } from "../api.js";
import { useAuth } from "../components/AuthContext.jsx";

function Stat({ label, value }) {
  return (
    <div className="card">
      <div className="hint">{label}</div>
      <div style={{ fontSize: 30, fontWeight: 800, marginTop: 8 }}>
        {value ?? 0}
      </div>
    </div>
  );
}

export default function Account() {
  const { account } = useAuth();
  const [data, setData] = useState(null);
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    let active = true;

    api.dashboard()
      .then((result) => {
        if (active) setData(result);
      })
      .catch((e) => {
        if (active) setError(e.message);
      })
      .finally(() => {
        if (active) setLoading(false);
      });

    return () => {
      active = false;
    };
  }, []);

  const profile = data?.account || account;
  const stats = data?.statistics;

  return (
    <div>
      <div className="page-heading">
        <div>
          <div className="eyebrow">PERSONAL WORKSPACE</div>
          <h1>My account</h1>
          <p className="lead">
            Account details and your private inspection activity.
          </p>
        </div>
      </div>

      <section className="card" style={{ marginBottom: 22 }}>
        <h2>Account details</h2>

        <div className="account-details">
          <div>
            <span className="hint">NAME</span>
            <strong>{profile?.name || "—"}</strong>
          </div>
          <div>
            <span className="hint">EMAIL</span>
            <strong>{profile?.email || "—"}</strong>
          </div>
          <div>
            <span className="hint">ACCOUNT CREATED</span>
            <strong>{profile?.created ? formatTime(profile.created) : "—"}</strong>
          </div>
          <div>
            <span className="hint">ACCOUNT ROLE</span>
            <strong>
              {profile?.role === "admin" ? "Administrator" : "Standard user"}
            </strong>
          </div>
        </div>
      </section>

      <section>
        <h2>Inspection statistics</h2>

        {loading && <p className="hint">Loading your statistics...</p>}
        {error && <div className="errbox" role="alert">{error}</div>}

        {stats && (
          <div className="dashboard-stats">
            <Stat label="TOTAL INSPECTIONS" value={stats.total_inspections} />
            <Stat label="ERRORS" value={stats.errors} />
            <Stat label="WARNINGS" value={stats.warnings} />
            <Stat label="SUGGESTIONS" value={stats.suggestions} />
            <Stat label="RESOLVED FINDINGS" value={stats.resolved} />
            <Stat label="OPEN FINDINGS" value={stats.open} />
          </div>
        )}
      </section>

      <section className="card" style={{ marginTop: 24 }}>
        <h2>Recent inspections</h2>

        {!loading && data?.recent_runs?.length === 0 && (
          <p className="hint">You haven't completed any inspections yet.</p>
        )}

        {data?.recent_runs?.map((run) => (
          <div className="account-run" key={run.id}>
            <div>
              <strong>{run.filename}</strong>
              <div className="hint">
                {formatTime(run.created)} · {run.category}
              </div>
            </div>
            <a href={`/runs/${run.id}`}>View report</a>
          </div>
        ))}
      </section>
    </div>
  );
}