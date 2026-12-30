import { useState } from "react";
import { Pill, SEVERITY_CLASS, STATUS_LABEL } from "./ui.jsx";

const ACTIONS = [
  ["accepted", "Accept"],
  ["rejected", "Reject"],
  ["corrected", "Corrected"],
  ["not_applicable", "Not applicable"],
];

export default function FindingCard({ finding, index, selected, onSelect, onStatus }) {
  const findingId = finding.finding_id;
  const [editing, setEditing] = useState(false);
  const [note, setNote] = useState(finding.note || "");
  const resolved = finding.status !== "open";
  const displayOcrText = (value) =>
    typeof value === "string" ? value.replaceAll("\u00C3\u02DC", "\u00D8") : value;

  const choose = (status) => {
    if (status === "corrected") {
      setEditing(true);                 // ask for the corrected reading first
      return;
    }
    setEditing(false);
    onStatus(findingId, status, "");
  };

  const saveCorrection = () => {
    if (!note.trim()) return;
    setEditing(false);
    onStatus(findingId, "corrected", note.trim());
  };

  return (
    <article
      id={`f${index}`}
      className={`fnd${selected ? " sel" : ""}`}
      data-sev={finding.severity}
      data-status={finding.status}
    >
      <header onClick={() => onSelect(index)}>
        <Pill tone={SEVERITY_CLASS[finding.severity]}>{finding.severity}</Pill>
        <Pill tone="gray">{finding.code}</Pill>
        <h4>{finding.title}</h4>
        <Pill tone="gray">{STATUS_LABEL[finding.status]}</Pill>
      </header>
      <p>{displayOcrText(finding.message)}</p>
      {finding.evidence && <div className="ev">{displayOcrText(finding.evidence)}</div>}
      {finding.suggested_verification && <div className="note-text">{displayOcrText(finding.suggested_verification)}</div>}
      {finding.status === "corrected" && finding.note && (
        <div className="note-text">Corrected reading: <b>{finding.note}</b></div>
      )}

      <div className="seg">
        {ACTIONS.map(([status, label]) => (
          <button key={status} className={finding.status === status ? "on" : ""} onClick={() => choose(status)}>
            {label}
          </button>
        ))}
        {resolved && <button onClick={() => onStatus(findingId, "open", "")}>Reopen</button>}
      </div>

      {editing && (
        <div className="note-edit">
          <input autoFocus value={note} placeholder="Enter the corrected reading or symbol"
                 onChange={(e) => setNote(e.target.value)}
                 onKeyDown={(e) => e.key === "Enter" && saveCorrection()} />
          <button className="btn sm primary" onClick={saveCorrection} disabled={!note.trim()}>Save</button>
          <button className="btn sm" onClick={() => setEditing(false)}>Cancel</button>
        </div>
      )}
    </article>
  );
}
