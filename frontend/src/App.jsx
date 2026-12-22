import { NavLink, Link, Route, Routes } from "react-router-dom";
import Home from "./pages/Home.jsx";
import Runs from "./pages/Runs.jsx";
import Run from "./pages/Run.jsx";
import History from "./pages/History.jsx";
import Quality from "./pages/Quality.jsx";
import { Logo } from "./components/ui.jsx";

const NAV = [
  ["/", "Verify", true],
  ["/runs", "Runs", false],
  ["/history", "Approved drawings", false],
  ["/quality", "Quality", false],
];

export default function App() {
  return (
    <>
      <div className="topbar">
        <div className="in">
          <Link className="brand" to="/">
            <Logo />
            <span className="bt">Drawing Checker</span>
          </Link>
          <nav className="nav">
            {NAV.map(([to, label, end]) => (
              <NavLink key={to} to={to} end={end} className={({ isActive }) => (isActive ? "on" : "")}>
                {label}
              </NavLink>
            ))}
          </nav>
        </div>
      </div>
      <main className="wrap">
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
      </main>
    </>
  );
}
