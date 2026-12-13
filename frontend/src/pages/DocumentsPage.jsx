import { useCallback, useEffect, useMemo, useState } from "react";
import { Badge, EmptyState, ErrorBanner, Spinner } from "../components/Feedback";
import Modal from "../components/Modal";
import { api, openDocument } from "../services/api";
import { useAuth } from "../services/auth";

const PROCESSING_TONE = { indexed: "success", failed: "danger", queued: "neutral", processing: "info" };
const VISIBILITY_LABEL = {
  company: "Whole company",
  department: "Department only",
  restricted: "Restricted (grants only)",
};

function UploadForm({ departments, onUploaded }) {
  const [file, setFile] = useState(null);
  const [departmentId, setDepartmentId] = useState("");
  const [visibility, setVisibility] = useState("department");
  const [effectiveDate, setEffectiveDate] = useState("");
  const [status, setStatus] = useState("active");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(null);

  const submit = async (event) => {
    event.preventDefault();
    setBusy(true);
    setError(null);
    const form = new FormData();
    form.append("file", file);
    form.append("department_id", departmentId);
    form.append("visibility", visibility);
    form.append("status", status);
    if (effectiveDate) form.append("effective_date", effectiveDate);
    try {
      await api.uploadDocument(form);
      setFile(null);
      event.target.reset();
      onUploaded();
    } catch (e) {
      setError(e);
    } finally {
      setBusy(false);
    }
  };

  return (
    <form className="panel form form-grid" onSubmit={submit}>
      <h2 className="panel-title">Upload a document</h2>
      <label className="span-2">
        File (PDF, DOCX or TXT)
        <input type="file" accept=".pdf,.docx,.txt" onChange={(e) => setFile(e.target.files[0] ?? null)} required />
      </label>
      <label>
        Department
        <select value={departmentId} onChange={(e) => setDepartmentId(e.target.value)} required>
          <option value="">Choose…</option>
          {departments.map((d) => (
            <option key={d.id} value={d.id}>
              {d.name}
            </option>
          ))}
        </select>
      </label>
      <label>
        Who can read it
        <select value={visibility} onChange={(e) => setVisibility(e.target.value)}>
          {Object.entries(VISIBILITY_LABEL).map(([value, label]) => (
            <option key={value} value={value}>
              {label}
            </option>
          ))}
        </select>
      </label>
      <label>
        Effective date
        <input type="date" value={effectiveDate} onChange={(e) => setEffectiveDate(e.target.value)} />
      </label>
      <label>
        Status
        <select value={status} onChange={(e) => setStatus(e.target.value)}>
          <option value="active">Active</option>
          <option value="superseded">Superseded</option>
        </select>
      </label>
      <ErrorBanner error={error} />
      <button className="btn btn-primary" disabled={busy || !file || !departmentId}>
        {busy ? "Uploading…" : "Upload"}
      </button>
    </form>
  );
}

function EditModal({ document, departments, onClose, onSaved }) {
  const [values, setValues] = useState({
    department_id: document.department_id,
    visibility: document.visibility,
    status: document.status,
    effective_date: document.effective_date ?? "",
  });
  const [error, setError] = useState(null);
  const set = (key) => (e) => setValues((v) => ({ ...v, [key]: e.target.value }));

  const save = async () => {
    setError(null);
    try {
      await api.updateDocument(document.id, {
        ...values,
        department_id: Number(values.department_id),
        effective_date: values.effective_date || null,
      });
      onSaved();
    } catch (e) {
      setError(e);
    }
  };

  return (
    <Modal
      title={`Edit ${document.filename}`}
      onClose={onClose}
      footer={
        <>
          <button className="btn" onClick={onClose}>
            Cancel
          </button>
          <button className="btn btn-primary" onClick={save}>
            Save
          </button>
        </>
      }
    >
      <div className="form">
        <label>
          Department
          <select value={values.department_id} onChange={set("department_id")}>
            {departments.map((d) => (
              <option key={d.id} value={d.id}>
                {d.name}
              </option>
            ))}
          </select>
        </label>
        <label>
          Who can read it
          <select value={values.visibility} onChange={set("visibility")}>
            {Object.entries(VISIBILITY_LABEL).map(([value, label]) => (
              <option key={value} value={value}>
                {label}
              </option>
            ))}
          </select>
        </label>
        <label>
          Status
          <select value={values.status} onChange={set("status")}>
            <option value="active">Active</option>
            <option value="superseded">Superseded (replaced by a newer document)</option>
          </select>
        </label>
        <label>
          Effective date
          <input type="date" value={values.effective_date} onChange={set("effective_date")} />
        </label>
        <ErrorBanner error={error} />
      </div>
    </Modal>
  );
}

function AccessModal({ document, departments, onClose }) {
  const [users, setUsers] = useState(null);
  const [grants, setGrants] = useState({ user_ids: [], department_ids: [] });
  const [error, setError] = useState(null);
  const [saved, setSaved] = useState(false);

  useEffect(() => {
    Promise.all([api.users(), api.documentAccess(document.id)])
      .then(([u, g]) => {
        setUsers(u);
        setGrants(g);
      })
      .catch(setError);
  }, [document.id]);

  const toggle = (key, id) =>
    setGrants((g) => ({
      ...g,
      [key]: g[key].includes(id) ? g[key].filter((x) => x !== id) : [...g[key], id],
    }));

  const save = async () => {
    setError(null);
    try {
      setGrants(await api.setDocumentAccess(document.id, grants));
      setSaved(true);
    } catch (e) {
      setError(e);
    }
  };

  return (
    <Modal
      title={`Extra access: ${document.filename}`}
      onClose={onClose}
      footer={
        <>
          {saved && <span className="muted">Saved.</span>}
          <button className="btn" onClick={onClose}>
            Close
          </button>
          <button className="btn btn-primary" onClick={save} disabled={!users}>
            Save access
          </button>
        </>
      }
    >
      <p className="muted small">
        Besides its visibility ({VISIBILITY_LABEL[document.visibility]}), these departments and people may read this
        document.
      </p>
      <ErrorBanner error={error} />
      {!users ? (
        <Spinner />
      ) : (
        <div className="access-columns">
          <fieldset>
            <legend>Departments</legend>
            {departments.map((d) => (
              <label key={d.id} className="check">
                <input
                  type="checkbox"
                  checked={grants.department_ids.includes(d.id)}
                  onChange={() => toggle("department_ids", d.id)}
                />
                {d.name}
              </label>
            ))}
          </fieldset>
          <fieldset>
            <legend>People</legend>
            {users
              .filter((u) => u.role !== "admin")
              .map((u) => (
                <label key={u.id} className="check">
                  <input type="checkbox" checked={grants.user_ids.includes(u.id)} onChange={() => toggle("user_ids", u.id)} />
                  {u.full_name} <span className="muted">({u.email})</span>
                </label>
              ))}
          </fieldset>
        </div>
      )}
    </Modal>
  );
}

export default function DocumentsPage() {
  const { user } = useAuth();
  const isAdmin = user.role === "admin";
  const [documents, setDocuments] = useState(null);
  const [departments, setDepartments] = useState([]);
  const [error, setError] = useState(null);
  const [editing, setEditing] = useState(null);
  const [granting, setGranting] = useState(null);
  const [filter, setFilter] = useState("");

  const load = useCallback(() => {
    setError(null);
    return Promise.all([api.documents(), api.departments()])
      .then(([docs, depts]) => {
        setDocuments(docs);
        setDepartments(depts);
      })
      .catch(setError);
  }, []);

  useEffect(() => {
    load();
  }, [load]);

  // Refresh every 2 seconds while documents are still being processed.
  const pending = documents?.some((d) => d.processing_status === "queued" || d.processing_status === "processing");
  useEffect(() => {
    if (!pending) return undefined;
    const timer = setInterval(() => api.documents().then(setDocuments).catch(() => {}), 2000);
    return () => clearInterval(timer);
  }, [pending]);

  const departmentName = useMemo(() => Object.fromEntries(departments.map((d) => [d.id, d.name])), [departments]);
  const shown = (documents ?? []).filter((d) => d.filename.toLowerCase().includes(filter.toLowerCase()));

  const act = (fn) => async () => {
    setError(null);
    try {
      await fn();
      await load();
    } catch (e) {
      setError(e);
    }
  };

  return (
    <div className="page">
      <div className="page-header">
        <h1>Documents</h1>
        <input
          className="search"
          type="search"
          placeholder="Filter by name…"
          value={filter}
          onChange={(e) => setFilter(e.target.value)}
          aria-label="Filter documents"
        />
      </div>
      {!isAdmin && <p className="muted">These are the documents the assistant can use to answer your questions.</p>}
      {isAdmin && <UploadForm departments={departments} onUploaded={load} />}
      <ErrorBanner error={error} onRetry={load} />

      {documents === null ? (
        <Spinner />
      ) : shown.length === 0 ? (
        <EmptyState title="No documents">{isAdmin ? "Upload a document to get started." : "No documents are shared with you yet."}</EmptyState>
      ) : (
        <div className="table-wrap">
          <table className="table">
            <thead>
              <tr>
                <th>Name</th>
                <th>Department</th>
                <th>Readable by</th>
                <th>Effective</th>
                <th>Status</th>
                <th>Processing</th>
                <th aria-label="Actions" />
              </tr>
            </thead>
            <tbody>
              {shown.map((d) => (
                <tr key={d.id}>
                  <td>
                    <button className="link" onClick={() => openDocument(d.id).catch(setError)}>
                      {d.filename}
                    </button>
                  </td>
                  <td>{departmentName[d.department_id] ?? "—"}</td>
                  <td>{VISIBILITY_LABEL[d.visibility]}</td>
                  <td>{d.effective_date ?? "—"}</td>
                  <td>{d.status === "superseded" ? <Badge tone="warning">Superseded</Badge> : <Badge>Active</Badge>}</td>
                  <td>
                    <Badge tone={PROCESSING_TONE[d.processing_status]} title={d.processing_error ?? ""}>
                      {d.processing_status}
                      {d.processing_status === "indexed" && ` · ${d.chunk_count} chunks`}
                    </Badge>
                    {d.processing_error && <div className="error-text small">{d.processing_error}</div>}
                  </td>
                  <td className="row-actions">
                    {isAdmin && (
                      <>
                        <button className="btn btn-small btn-ghost" onClick={() => setEditing(d)}>
                          Edit
                        </button>
                        <button className="btn btn-small btn-ghost" onClick={() => setGranting(d)}>
                          Access
                        </button>
                        <button className="btn btn-small btn-ghost" onClick={act(() => api.reindexDocument(d.id))}>
                          Re-index
                        </button>
                        <button
                          className="btn btn-small btn-danger"
                          onClick={act(async () => {
                            if (window.confirm(`Delete ${d.filename}? Its search data is removed too.`)) {
                              await api.deleteDocument(d.id);
                            }
                          })}
                        >
                          Delete
                        </button>
                      </>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      {editing && (
        <EditModal
          document={editing}
          departments={departments}
          onClose={() => setEditing(null)}
          onSaved={() => {
            setEditing(null);
            load();
          }}
        />
      )}
      {granting && <AccessModal document={granting} departments={departments} onClose={() => setGranting(null)} />}
    </div>
  );
}
