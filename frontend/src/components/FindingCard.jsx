
import { useState } from "react";
import { Pill, SEVERITY_CLASS, STATUS_LABEL } from "./ui.jsx";

const ACTIONS = [
  ["accepted", "Accept"],
  ["rejected", "Reject"],
  ["corrected", "Corrected"],
  ["not_applicable", "Not applicable"],
  ["open", "Reopen"],
];

export default function FindingCard({
  finding,
  index,
  selected,
  onSelect,
  onStatus,
}) {
  const findingId = finding.finding_id;

  const [editing, setEditing] = useState(false);
  const [pendingStatus, setPendingStatus] = useState("");
  const [reviewer, setReviewer] = useState("");
  const [note, setNote] = useState(finding.note || "");

  const resolved = finding.status !== "open";

  const displayOcrText = (value) =>
    typeof value === "string"
      ? value.replaceAll("\u00C3\u02DC", "\u00D8")
      : value;

  const choose = (status) => {
    setPendingStatus(status);
    setNote(status === "corrected" ? "" : finding.note || "");
    setReviewer("");
    setEditing(true);
  };

  const saveDecision = () => {
    if (!reviewer.trim()) return;

    if (pendingStatus === "corrected" && !note.trim()) return;

    onStatus(
      findingId,
      pendingStatus,
      note.trim(),
      reviewer.trim()
    );

    setEditing(false);
  };

  const cancelDecision = () => {
    setEditing(false);
    setPendingStatus("");
  };

  return (
    <article
      id={`f${index}`}
      className={`fnd${selected ? " sel" : ""}`}
      data-sev={finding.severity}
      data-status={finding.status}
    >
      <header onClick={() => onSelect(index)}>
        <Pill tone={SEVERITY_CLASS[finding.severity]}>
          {finding.severity}
        </Pill>
        <Pill tone="gray">{finding.code}</Pill>
        {finding.page_number && (
          <Pill tone="gray">PDF page {finding.page_number}</Pill>
        )}
        <h4>{finding.title}</h4>
        <Pill tone="gray">{STATUS_LABEL[finding.status]}</Pill>
      </header>

      <p>{displayOcrText(finding.message)}</p>

      <div className="note-text">
        {finding.severity === "ERROR"
          ? "Checker error: verify this result against configured requirements and the source drawing."
          : finding.severity === "WARNING"
            ? "Review warning: confirm the condition against the source drawing and applicable project requirements."
            : "Review suggestion: a heuristic or optional check, not an engineering requirement."}
      </div>

      {finding.evidence && (
        <div className="ev">{displayOcrText(finding.evidence)}</div>
      )}
      {!finding.evidence && (
        <div className="ev">No additional extracted evidence was recorded; inspect the source drawing.</div>
      )}

      <div className="note-text" aria-label="Drawing highlight status">
        {finding.highlight_geometry?.length
          ? "Source geometry or region highlighted; verify the affected feature."
          : finding.location
            ? "Source location available; exact affected geometry could not be resolved."
            : "Exact highlighting unavailable: no source location was established."}
      </div>

      {finding.suggested_verification && (
        <div className="note-text">
          {displayOcrText(finding.suggested_verification)}
        </div>
      )}

      {finding.status === "corrected" && finding.note && (
        <div className="note-text">
          Corrected reading: <b>{finding.note}</b>
        </div>
      )}

      <div className="seg">
        {ACTIONS.filter(([status]) =>
          status === "open" ? resolved : status !== finding.status
        ).map(([status, label]) => (
          <button
            key={status}
            className={finding.status === status ? "on" : ""}
            onClick={() => choose(status)}
          >
            {label}
          </button>
        ))}
      </div>

      {editing && (
        <div className="note-edit">
          <h4>
            {ACTIONS.find(([status]) => status === pendingStatus)?.[1]}
            {" — Review details"}
          </h4>

          <label>
            Reviewer name *
            <input
              autoFocus
              value={reviewer}
              placeholder="Enter reviewer name"
              onChange={(e) => setReviewer(e.target.value)}
            />
          </label>

          <label>
            {pendingStatus === "corrected"
              ? "Corrected reading or symbol *"
              : "Decision note (optional)"}

            <input
              value={note}
              placeholder={
                pendingStatus === "corrected"
                  ? "Enter corrected reading"
                  : "Enter reason or review comments"
              }
              onChange={(e) => setNote(e.target.value)}
              onKeyDown={(e) =>
                e.key === "Enter" && saveDecision()
              }
            />
          </label>

          <button
            className="btn sm primary"
            onClick={saveDecision}
            disabled={
              !reviewer.trim() ||
              (pendingStatus === "corrected" && !note.trim())
            }
          >
            Save decision
          </button>

          <button
            className="btn sm"
            onClick={cancelDecision}
          >
            Cancel
          </button>
        </div>
      )}
    </article>
  );
}
