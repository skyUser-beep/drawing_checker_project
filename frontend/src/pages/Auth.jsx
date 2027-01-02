import { useState } from "react";
import { Link, Navigate, useNavigate } from "react-router-dom";
import { useAuth } from "../components/AuthContext.jsx";
import { useToast } from "../components/Toast.jsx";
import { Logo } from "../components/ui.jsx";

export default function Auth({ mode = "login" }) {
  const isSignup = mode === "signup";
  const { account, login, signup } = useAuth();
  const toast = useToast();
  const navigate = useNavigate();

  const [name, setName] = useState("");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  if (account) return <Navigate to="/" replace />;

  async function submit(event) {
    event.preventDefault();
    setBusy(true);
    setError("");

    try {
      if (isSignup) {
        await signup(name.trim(), email.trim(), password);
        toast("Account created successfully");
      } else {
        await login(email.trim(), password);
        toast("Welcome back");
      }

      navigate("/", { replace: true });
    } catch (e) {
      setError(e.message);
      toast(e.message, "err");
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="auth-page">
      <div className="auth-card card">
        <Link className="auth-brand" to="/">
          <Logo />
          <span>Drawing Checker</span>
        </Link>

        <div className="eyebrow">ENGINEERING QUALITY WORKSPACE</div>
        <h1>{isSignup ? "Create your account" : "Welcome back"}</h1>
        <p className="lead">
          {isSignup
            ? "Create an account to manage your private inspection records."
            : "Sign in to access your inspection workspace."}
        </p>

        {error && <div className="errbox" role="alert">{error}</div>}

        <form onSubmit={submit}>
          {isSignup && (
            <label className="auth-field">
              <span>Full name</span>
              <input
                value={name}
                onChange={(e) => setName(e.target.value)}
                autoComplete="name"
                maxLength={100}
                required
              />
            </label>
          )}

          <label className="auth-field">
            <span>Email address</span>
            <input
              type="email"
              value={email}
              onChange={(e) => setEmail(e.target.value)}
              autoComplete="email"
              maxLength={254}
              required
            />
          </label>

          <label className="auth-field">
            <span>Password</span>
            <input
              type="password"
              value={password}
              onChange={(e) => setPassword(e.target.value)}
              autoComplete={isSignup ? "new-password" : "current-password"}
              minLength={isSignup ? 12 : undefined}
              maxLength={1024}
              required
            />
            {isSignup && (
              <small>Use at least 12 characters.</small>
            )}
          </label>

          <button className="btn primary auth-submit" disabled={busy}>
            {busy
              ? "Please wait..."
              : isSignup
                ? "Create account"
                : "Sign in"}
          </button>
        </form>

        <p className="auth-switch">
          {isSignup ? "Already registered?" : "New to Drawing Checker?"}{" "}
          <Link to={isSignup ? "/login" : "/signup"}>
            {isSignup ? "Sign in" : "Create an account"}
          </Link>
        </p>
      </div>
    </div>
  );
}