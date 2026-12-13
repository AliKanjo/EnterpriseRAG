import { useCallback, useEffect, useState } from "react";
import { EmptyState, ErrorBanner, Spinner } from "../components/Feedback";
import { api } from "../services/api";

const ACTIONS = [
  "login", "login_failed", "user_created", "user_updated", "department_created", "document_uploaded",
  "document_updated", "document_access_changed", "document_reindexed", "document_deleted", "password_changed",
];

function Stat({ label, value, detail }) {
  return (
    <div className="stat">
      <span className="stat-label">{label}</span>
      <span className="stat-value">{value}</span>
      {detail && <span className="stat-detail">{detail}</span>}
    </div>
  );
}

const percent = (part, total) => (total ? `${Math.round((part / total) * 100)}%` : "—");

export default function DashboardPage() {
  const [stats, setStats] = useState(null);
  const [logs, setLogs] = useState([]);
  const [action, setAction] = useState("");
  const [more, setMore] = useState(false);
  const [error, setError] = useState(null);

  const loadLogs = useCallback(
    async (offset = 0) => {
      const page = await api.auditLogs({ limit: 50, offset, action: action || undefined });
      setLogs((current) => (offset ? [...current, ...page] : page));
      setMore(page.length === 50);
    },
    [action],
  );

  const load = useCallback(() => {
    setError(null);
    Promise.all([api.stats().then(setStats), loadLogs(0)]).catch(setError);
  }, [loadLogs]);

  useEffect(() => {
    load();
  }, [load]);

  if (!stats && !error) return <Spinner />;

  return (
    <div className="page">
      <h1>Dashboard</h1>
      <ErrorBanner error={error} onRetry={load} />
      {stats && (
        <div className="stats">
          <Stat label="Documents" value={stats.documents.total} detail={`${stats.documents.indexed} indexed`} />
          <Stat
            label="Failed processing"
            value={stats.documents.failed}
            detail={stats.documents.queued + stats.documents.processing ? `${stats.documents.queued + stats.documents.processing} in progress` : "none in progress"}
          />
          <Stat label="Users" value={stats.users.total} detail={`${stats.users.active} active`} />
          <Stat label="Questions" value={stats.questions.total} detail={`${stats.questions.answered} answered`} />
          <Stat
            label="Refused (insufficient evidence)"
            value={stats.questions.refused}
            detail={`${percent(stats.questions.refused, stats.questions.total)} of questions`}
          />
          <Stat
            label="Feedback"
            value={`👍 ${stats.feedback.positive} · 👎 ${stats.feedback.negative}`}
            detail={`${percent(stats.feedback.positive, stats.feedback.positive + stats.feedback.negative)} positive`}
          />
        </div>
      )}

      <div className="page-header">
        <h2>Activity log</h2>
        <select value={action} onChange={(e) => setAction(e.target.value)} aria-label="Filter by action">
          <option value="">All actions</option>
          {ACTIONS.map((a) => (
            <option key={a} value={a}>
              {a.replaceAll("_", " ")}
            </option>
          ))}
        </select>
      </div>
      {logs.length === 0 ? (
        <EmptyState title="No activity recorded" />
      ) : (
        <div className="table-wrap">
          <table className="table">
            <thead>
              <tr>
                <th>When</th>
                <th>Action</th>
                <th>By user</th>
                <th>Target</th>
                <th>Details</th>
              </tr>
            </thead>
            <tbody>
              {logs.map((log) => (
                <tr key={log.id}>
                  <td className="nowrap">{new Date(log.created_at).toLocaleString()}</td>
                  <td>{log.action.replaceAll("_", " ")}</td>
                  <td>{log.actor_email ?? (log.actor_id ? `user ${log.actor_id}` : "—")}</td>
                  <td>{log.target_type ? `${log.target_type} ${log.target_id}` : "—"}</td>
                  <td className="mono small">{log.details ? JSON.stringify(log.details) : ""}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {more && (
        <button className="btn" onClick={() => loadLogs(logs.length).catch(setError)}>
          Load more
        </button>
      )}
    </div>
  );
}
