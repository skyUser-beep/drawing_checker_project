// Small presentational helpers shared by the pages.
export const SEVERITY_CLASS = { ERROR: "err", WARNING: "warn", SUGGESTION: "info" };
export const STATUS_LABEL = {
  open: "Open",
  accepted: "Accepted",
  rejected: "Rejected",
  corrected: "Corrected",
  not_applicable: "Not applicable",
};

export function Pill({ tone = "", children }) {
  return <span className={`pill ${tone}`.trim()}>{children}</span>;
}

export function RunStatus({ run }) {
  if (run.signoff) return <Pill tone="ok">Signed: {run.signoff}</Pill>;
  if (run.errors) return <Pill tone="err">{run.errors} open error{run.errors === 1 ? "" : "s"}</Pill>;
  return <Pill tone="warn">Review pending</Pill>;
}

export const Logo = () => (
  <svg viewBox="0 0 32 32" fill="none" width="28" height="28" aria-hidden="true">
    <rect width="32" height="32" rx="8" fill="#17374b" />
    <path d="M8 22V10h9a4 4 0 010 8h-5" stroke="#fff" strokeWidth="2.4" strokeLinecap="round" strokeLinejoin="round" />
    <circle cx="22.5" cy="22.5" r="3" stroke="#48c2a8" strokeWidth="2" />
  </svg>
);
