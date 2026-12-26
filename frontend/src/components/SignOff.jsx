import { useState } from "react";

export default function SignOff({ run, blockedByImage, imageKind, onSignOff }) {
  const [name, setName] = useState("");
  const [busy, setBusy] = useState(false);

  if (run.signoff) {
    return <div className="banner ok">Signed off by {run.signoff}. Final engineering approval recorded.</div>;
  }
  const unresolved = run.findings.filter((finding) => finding.status === "open").length;
  const isCadInspection = imageKind === "cad_inspection";
  const blocked = unresolved > 0 || blockedByImage || isCadInspection;
  const hint = unresolved > 0
    ? `${unresolved} finding(s) remain unreviewed (${run.counts.errors} errors, ${run.counts.warnings} warnings, ${run.counts.suggestions} suggestions). Review every finding first.`
    : isCadInspection
      ? "CAD inspection images require their dedicated manual review workflow."
      : blockedByImage
        ? "Image validation is not confirmed. Manual review is required."
        : "All findings reviewed. Enter your name and sign off.";

  async function submit() {
    setBusy(true);
    try {
      await onSignOff(name);
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="signbox">
      <h3 style={{ marginTop: 0 }}>Final engineering approval</h3>
      <div className="row">
        <input value={name} onChange={(e) => setName(e.target.value)} placeholder="Engineer name" />
        <button className="btn primary" disabled={blocked || busy || !name.trim()} onClick={submit}>
          Sign off drawing
        </button>
      </div>
      <div className="hint">{hint}</div>
    </div>
  );
}
