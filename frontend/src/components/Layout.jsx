import { useState } from "react";
import { NavLink, Outlet } from "react-router-dom";
import { api } from "../services/api";
import { useAuth } from "../services/auth";
import { ErrorBanner } from "./Feedback";
import Modal from "./Modal";

function ChangePassword({ onClose }) {
  const [current, setCurrent] = useState("");
  const [next, setNext] = useState("");
  const [error, setError] = useState(null);
  const [done, setDone] = useState(false);
  const submit = async (event) => {
    event.preventDefault();
    setError(null);
    try {
      await api.changePassword(current, next);
      setDone(true);
    } catch (e) {
      setError(e);
    }
  };
  return (
    <Modal title="Change password" onClose={onClose}>
      {done ? (
        <p>Your password was changed.</p>
      ) : (
        <form onSubmit={submit} className="form">
          <label>
            Current password
            <input type="password" value={current} onChange={(e) => setCurrent(e.target.value)} required autoComplete="current-password" />
          </label>
          <label>
            New password
            <input type="password" value={next} onChange={(e) => setNext(e.target.value)} required autoComplete="new-password" />
            <span className="hint">At least 12 characters, with upper-case and lower-case letters and digits.</span>
          </label>
          <ErrorBanner error={error} />
          <button className="btn btn-primary">Change password</button>
        </form>
      )}
    </Modal>
  );
}

export default function Layout() {
  const { user, logout } = useAuth();
  const [changing, setChanging] = useState(false);
  const isAdmin = user?.role === "admin";
  return (
    <div className="app">
      <header className="topbar">
        <span className="brand">
          <span className="brand-mark" aria-hidden="true">◆</span> Knowledge Assistant
        </span>
        <nav className="nav">
          <NavLink to="/" end>
            Chat
          </NavLink>
          <NavLink to="/documents">Documents</NavLink>
          {isAdmin && <NavLink to="/admin">Dashboard</NavLink>}
          {isAdmin && <NavLink to="/users">Users</NavLink>}
        </nav>
        <div className="user-menu">
          <span className="muted">
            {user?.full_name}
            {isAdmin && " · Admin"}
          </span>
          <button className="btn btn-small btn-ghost" onClick={() => setChanging(true)}>
            Password
          </button>
          <button className="btn btn-small" onClick={logout}>
            Log out
          </button>
        </div>
      </header>
      <main className="main">
        <Outlet />
      </main>
      {changing && <ChangePassword onClose={() => setChanging(false)} />}
    </div>
  );
}
