import { useEffect, useState } from "react";
import { api } from "../api.js";
import { useToast } from "../components/Toast.jsx";

const percent = (value) => (value === null || value === undefined ? "n/a" : `${Math.round(value * 100)}%`);

/** How often engineers kept each finding code. Codes engineers keep rejecting are candidates for tuning. */
export default function Quality() {
  const toast = useToast();
  const [rows, setRows] = useState(null);

  useEffect(() => {
    api.acceptance().then(setRows).catch((e) => toast(e.message, "err"));
  }, [toast]);

  return (
    <>
      <h1>Quality</h1>
      <p className="lead">
        For each finding code: how many reviewed findings engineers accepted or corrected (useful) versus rejected
        or marked not applicable (noise). Use it to tune the checks that engineers keep dismissing.
      </p>
      {rows === null ? (
        <div className="card empty">Loading...</div>
      ) : rows.length === 0 ? (
        <div className="card empty">No findings have been reviewed yet. Accept or reject findings on a run page.</div>
      ) : (
        <div className="card scroll-x" style={{ padding: 6 }}>
          <table>
            <thead>
              <tr><th>Code</th><th>Reviewed</th><th>Accepted</th><th>Corrected</th><th>Rejected</th><th>Not applicable</th><th>Still open</th><th>Acceptance</th></tr>
            </thead>
            <tbody>
              {rows.map((r) => (
                <tr key={r.code}>
                  <td><b>{r.code}</b></td><td>{r.reviewed}</td><td>{r.accepted}</td><td>{r.corrected}</td>
                  <td>{r.rejected}</td><td>{r.not_applicable}</td><td>{r.open}</td>
                  <td><b>{percent(r.acceptance_rate)}</b></td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </>
  );
}
