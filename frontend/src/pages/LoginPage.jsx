import { useEffect, useState } from "react";
import { Navigate, useLocation, useNavigate } from "react-router-dom";
import { ErrorBanner } from "../components/Feedback";
import { api } from "../services/api";
import { useAuth } from "../services/auth";

export default function LoginPage() {
  const { user, login } = useAuth();
  const navigate = useNavigate();
  const location = useLocation();
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState(null);
  const [busy, setBusy] = useState(false);
  const [demo, setDemo] = useState(null);

  // A public demo publishes a shared employee login; elsewhere the server returns {}.
  useEffect(() => {
    let active = true;
    api.demoLogin()
      .then((data) => active && data?.email && setDemo(data))
      .catch(() => {});
    return () => {
      active = false;
    };
  }, []);

  if (user) return <Navigate to={location.state?.from ?? "/"} replace />;

  const submit = async (event) => {
    event.preventDefault();
    setBusy(true);
    setError(null);
    try {
      await login(email.trim(), password);
      navigate(location.state?.from ?? "/", { replace: true });
    } catch (e) {
      setError(e);
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="login-page">
      <form className="login-card form" onSubmit={submit}>
        <div className="brand brand-large">
          <span className="brand-mark" aria-hidden="true">◆</span> Knowledge Assistant
        </div>
        <p className="muted">Answers from your company's documents, with the sources to prove them.</p>
        {demo && (
          <div className="demo-login">
            <p>
              <strong>Try the demo</strong> as an HR employee:
              <br />
              {demo.email} / {demo.password}
            </p>
            <button
              type="button"
              className="btn"
              onClick={() => {
                setEmail(demo.email);
                setPassword(demo.password);
              }}
            >
              Fill in
            </button>
          </div>
        )}
        <label>
          E-mail
          <input type="email" value={email} onChange={(e) => setEmail(e.target.value)} required autoComplete="username" />
        </label>
        <label>
          Password
          <input type="password" value={password} onChange={(e) => setPassword(e.target.value)} required autoComplete="current-password" />
        </label>
        <ErrorBanner error={error} />
        <button className="btn btn-primary" disabled={busy}>
          {busy ? "Signing in…" : "Sign in"}
        </button>
      </form>
    </div>
  );
}
