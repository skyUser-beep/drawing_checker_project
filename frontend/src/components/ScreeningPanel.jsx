import { useState } from "react";

// The server message is "<finding>. Trained classifier unavailable: <path>. Using heuristic screening
// only. <evidence>". Keep the useful sentence visible and fold the technical part into a details block.
export function splitScreeningMessage(message = "") {
  const marker = "Using heuristic screening only.";
  const at = message.indexOf(marker);
  if (at === -1) return { summary: message, technical: "" };
  return {
    summary: message.slice(at + marker.length).trim(),
    technical: message.slice(0, at + marker.length).trim(),
  };
}

const LOW_RESOLUTION_PX = 700;

/**
 * Explains why an image was held back, says what to do next, and lets an engineer explicitly confirm
 * the image as a 2D drawing (recorded by name) so that the full analysis runs.
 */
export default function ScreeningPanel({ run, imageBlocked, isCad, onConfirm }) {
  const [name, setName] = useState("");
  const [busy, setBusy] = useState(false);
  const status = run.validation.status;
  const { summary, technical } = splitScreeningMessage(run.validation.message);
  const info = run.image;
  const smallSide = info?.width && info?.height ? Math.min(info.width, info.height) : null;
  const canConfirm = imageBlocked && !isCad && !run.signoff && status !== "not_engineering";

  const headline = isCad
    ? "CAD inspection image: dedicated manual review required; no 2D drawing checks were run."
    : status === "likely_drawing"
      ? "Image confirmed as a likely engineering drawing."
      : status === "not_engineering"
        ? "This image does not appear to be an engineering drawing. No drawing checks were run."
        : "This image could not be confidently identified as an engineering drawing. No drawing checks were run.";

  async function submit() {
    setBusy(true);
    try {
      await onConfirm(name);
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className={`alert ${imageBlocked ? "warn" : ""}`}
         style={imageBlocked ? undefined : { background: "var(--ok-bg)", color: "var(--ok)" }}>
      {headline}
      {summary && <small>{summary}</small>}
      {technical && (
        <details style={{ marginTop: 6 }}>
          <summary style={{ cursor: "pointer", fontSize: 12 }}>Screening details</summary>
          <small>{technical}</small>
        </details>
      )}

      {imageBlocked && !isCad && (
        <div style={{ marginTop: 12, fontWeight: 400 }}>
          <b>What you can do</b>
          <ul style={{ margin: "6px 0 0", paddingLeft: 18 }}>
            {smallSide !== null && smallSide < LOW_RESOLUTION_PX && (
              <li>
                This image is only {info.width} &times; {info.height} px, so small dimension text cannot be read
                reliably. Use a sharper image (about 1200 px or more on the long side, or a 300 DPI scan).
              </li>
            )}
            <li>
              If this is a <b>3D CAD inspection screenshot</b>, upload it again with{" "}
              <i>Raster image workflow &rarr; 3D CAD inspection</i>.
            </li>
            {canConfirm && (
              <li>
                If you can see that it is a 2D engineering drawing, confirm it below. The checks then run on
                unscreened OCR results and your name is recorded.
              </li>
            )}
          </ul>
          {canConfirm && (
            <div className="note-edit" style={{ marginTop: 10 }}>
              <input value={name} onChange={(e) => setName(e.target.value)} placeholder="Your name" />
              <button className="btn sm primary" disabled={busy || !name.trim()} onClick={submit}>
                {busy ? "Analysing..." : "Confirm as engineering drawing and run checks"}
              </button>
            </div>
          )}
        </div>
      )}
    </div>
  );
}
