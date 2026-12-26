import { useState } from "react";
import { NavLink, Link, Route, Routes, useLocation } from "react-router-dom";
import Home from "./pages/Home.jsx";
import Runs from "./pages/Runs.jsx";
import Run from "./pages/Run.jsx";
import History from "./pages/History.jsx";
import Quality from "./pages/Quality.jsx";
import { Logo } from "./components/ui.jsx";

const NAV = [
  ["/", "Overview", "overview", true],
  ["/runs", "Inspection runs", "runs", false],
  ["/history", "Approved library", "library", false],
  ["/quality", "Quality insights", "quality", false],
];

const ICON_PATHS = {
  overview: <><rect x="3" y="3" width="7" height="7" rx="1" /><rect x="14" y="3" width="7" height="7" rx="1" /><rect x="3" y="14" width="7" height="7" rx="1" /><rect x="14" y="14" width="7" height="7" rx="1" /></>,
  runs: <><path d="M8 6h13M8 12h13M8 18h13" /><path d="M3 6h.01M3 12h.01M3 18h.01" /></>,
  library: <><path d="M3 6.5 12 3l9 3.5v13L12 23l-9-3.5z" /><path d="m3.5 7 8.5 3.5L20.5 7M12 10.5V22" /></>,
  quality: <><path d="M4 19V5M4 19h17" /><path d="m7 15 4-4 3 2 6-7" /></>,
  menu: <><path d="M4 6h16M4 12h16M4 18h16" /></>,
};

function Icon({ name }) {
  return (
    <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.7"
         strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
      {ICON_PATHS[name]}
    </svg>
  );
}

function currentPage(pathname) {
  if (pathname.startsWith("/runs/")) return "Inspection report";
  return NAV.find(([to, , , end]) => (end ? pathname === to : pathname.startsWith(to)))?.[1] || "Workspace";
}

export default function App() {
  const [mobileNavOpen, setMobileNavOpen] = useState(false);
  const location = useLocation();

  return (
    <div className="app-shell">
      <aside className={`sidebar${mobileNavOpen ? " open" : ""}`} aria-label="Primary navigation">
        <Link className="sidebar-brand" to="/" onClick={() => setMobileNavOpen(false)}>
          <Logo />
          <span>
            <b>Drawing Checker</b>
            <small>ENGINEERING QUALITY</small>
          </span>
        </Link>

        <div className="sidebar-section-label">WORKSPACE</div>
        <nav className="sidebar-nav">
          {NAV.map(([to, label, icon, end]) => (
            <NavLink
              key={to}
              to={to}
              end={end}
              className={({ isActive }) => `sidebar-link${isActive ? " active" : ""}`}
              onClick={() => setMobileNavOpen(false)}
            >
              <Icon name={icon} />
              <span>{label}</span>
            </NavLink>
          ))}
        </nav>

        <div className="sidebar-spacer" />
        <div className="sidebar-note">
          <span className="sidebar-note-mark" aria-hidden="true">⌖</span>
          <div><b>Local inspection workspace</b><small>Your files stay in this environment.</small></div>
        </div>
        <div className="sidebar-version">DRAWING CHECKER <span>LOCAL</span></div>
      </aside>

      {mobileNavOpen && (
        <button className="nav-backdrop" aria-label="Close navigation" onClick={() => setMobileNavOpen(false)} />
      )}

      <main className="app-main">
        <header className="mobile-header">
          <button
            type="button"
            className="mobile-menu-button"
            aria-label="Open navigation"
            aria-expanded={mobileNavOpen}
            onClick={() => setMobileNavOpen((open) => !open)}
          >
            <Icon name="menu" />
          </button>
          <Link className="mobile-brand" to="/"><Logo /><span>Drawing Checker</span></Link>
          <span className="mobile-local-mark"><i /> LOCAL</span>
        </header>

        <div className="workspace-topline">
          <div className="breadcrumbs"><span>WORKSPACE</span><b>/</b>{currentPage(location.pathname)}</div>
          <div className="workspace-status"><i /> Local workspace</div>
        </div>

        <div className="page-content">
          <Routes>
            <Route path="/" element={<Home />} />
            <Route path="/runs" element={<Runs />} />
            <Route path="/runs/:id" element={<Run />} />
            <Route path="/history" element={<History />} />
            <Route path="/quality" element={<Quality />} />
            <Route
              path="*"
              element={
                <div className="card errbox">
                  <h1>Page not found</h1>
                  <Link className="btn primary" to="/">Back to upload</Link>
                </div>
              }
            />
          </Routes>
        </div>
      </main>
    </div>
  );
}
