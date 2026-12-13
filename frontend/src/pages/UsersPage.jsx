import { useCallback, useEffect, useMemo, useState } from "react";
import { Badge, ErrorBanner, Spinner } from "../components/Feedback";
import Modal from "../components/Modal";
import { api } from "../services/api";
import { useAuth } from "../services/auth";

const EMPTY = { email: "", full_name: "", password: "", role: "employee", department_id: "" };

function NewUserForm({ departments, onCreated }) {
  const [values, setValues] = useState(EMPTY);
  const [error, setError] = useState(null);
  const set = (key) => (e) => setValues((v) => ({ ...v, [key]: e.target.value }));
  const submit = async (event) => {
    event.preventDefault();
    setError(null);
    try {
      await api.createUser({ ...values, department_id: values.department_id ? Number(values.department_id) : null });
      setValues(EMPTY);
      onCreated();
    } catch (e) {
      setError(e);
    }
  };
  return (
    <form className="panel form form-grid" onSubmit={submit}>
      <h2 className="panel-title">Add an employee</h2>
      <label>
        Full name
        <input value={values.full_name} onChange={set("full_name")} required />
      </label>
      <label>
        E-mail
        <input type="email" value={values.email} onChange={set("email")} required autoComplete="off" />
      </label>
      <label>
        First password
        <input type="password" value={values.password} onChange={set("password")} required autoComplete="new-password" />
        <span className="hint">12+ characters, upper and lower case and digits. Share it privately.</span>
      </label>
      <label>
        Department
        <select value={values.department_id} onChange={set("department_id")}>
          <option value="">None</option>
          {departments.map((d) => (
            <option key={d.id} value={d.id}>
              {d.name}
            </option>
          ))}
        </select>
      </label>
      <label>
        Role
        <select value={values.role} onChange={set("role")}>
          <option value="employee">Employee</option>
          <option value="admin">Administrator</option>
        </select>
      </label>
      <ErrorBanner error={error} />
      <button className="btn btn-primary">Add user</button>
    </form>
  );
}

function ResetPassword({ user, onClose }) {
  const [password, setPassword] = useState("");
  const [error, setError] = useState(null);
  const [done, setDone] = useState(false);
  const save = async (event) => {
    event.preventDefault();
    setError(null);
    try {
      await api.updateUser(user.id, { password });
      setDone(true);
    } catch (e) {
      setError(e);
    }
  };
  return (
    <Modal title={`Reset password: ${user.full_name}`} onClose={onClose}>
      {done ? (
        <p>The password was changed. Share the new one privately.</p>
      ) : (
        <form className="form" onSubmit={save}>
          <label>
            New password
            <input type="password" value={password} onChange={(e) => setPassword(e.target.value)} required autoComplete="new-password" />
          </label>
          <ErrorBanner error={error} />
          <button className="btn btn-primary">Set password</button>
        </form>
      )}
    </Modal>
  );
}

export default function UsersPage() {
  const { user: me } = useAuth();
  const [users, setUsers] = useState(null);
  const [departments, setDepartments] = useState([]);
  const [newDepartment, setNewDepartment] = useState("");
  const [resetting, setResetting] = useState(null);
  const [error, setError] = useState(null);

  const load = useCallback(() => {
    setError(null);
    return Promise.all([api.users(), api.departments()])
      .then(([u, d]) => {
        setUsers(u);
        setDepartments(d);
      })
      .catch(setError);
  }, []);

  useEffect(() => {
    load();
  }, [load]);

  const departmentName = useMemo(() => Object.fromEntries(departments.map((d) => [d.id, d.name])), [departments]);

  const update = async (id, changes) => {
    setError(null);
    try {
      const updated = await api.updateUser(id, changes);
      setUsers((list) => list.map((u) => (u.id === id ? updated : u)));
    } catch (e) {
      setError(e);
    }
  };

  const addDepartment = async (event) => {
    event.preventDefault();
    setError(null);
    try {
      await api.createDepartment(newDepartment.trim());
      setNewDepartment("");
      load();
    } catch (e) {
      setError(e);
    }
  };

  if (users === null && !error) return <Spinner />;

  return (
    <div className="page">
      <h1>Users and access</h1>
      <ErrorBanner error={error} onRetry={load} />
      <div className="two-columns">
        <NewUserForm departments={departments} onCreated={load} />
        <form className="panel form" onSubmit={addDepartment}>
          <h2 className="panel-title">Departments</h2>
          <ul className="chips">
            {departments.map((d) => (
              <li key={d.id}>{d.name}</li>
            ))}
          </ul>
          <label>
            New department
            <input value={newDepartment} onChange={(e) => setNewDepartment(e.target.value)} required maxLength={50} />
          </label>
          <button className="btn">Add department</button>
        </form>
      </div>

      {users && (
        <div className="table-wrap">
          <table className="table">
            <thead>
              <tr>
                <th>Name</th>
                <th>E-mail</th>
                <th>Department</th>
                <th>Role</th>
                <th>Status</th>
                <th aria-label="Actions" />
              </tr>
            </thead>
            <tbody>
              {users.map((u) => {
                const self = u.id === me.id;
                return (
                  <tr key={u.id} className={u.is_active ? "" : "row-inactive"}>
                    <td>
                      {u.full_name}
                      {self && <span className="muted"> (you)</span>}
                    </td>
                    <td>{u.email}</td>
                    <td>
                      <select
                        value={u.department_id ?? ""}
                        onChange={(e) => update(u.id, { department_id: e.target.value ? Number(e.target.value) : null })}
                        aria-label={`Department of ${u.full_name}`}
                      >
                        <option value="">None</option>
                        {departments.map((d) => (
                          <option key={d.id} value={d.id}>
                            {departmentName[d.id]}
                          </option>
                        ))}
                      </select>
                    </td>
                    <td>
                      <select
                        value={u.role}
                        disabled={self}
                        onChange={(e) => update(u.id, { role: e.target.value })}
                        aria-label={`Role of ${u.full_name}`}
                      >
                        <option value="employee">Employee</option>
                        <option value="admin">Administrator</option>
                      </select>
                    </td>
                    <td>{u.is_active ? <Badge tone="success">Active</Badge> : <Badge>Deactivated</Badge>}</td>
                    <td className="row-actions">
                      <button className="btn btn-small btn-ghost" onClick={() => setResetting(u)}>
                        Reset password
                      </button>
                      {!self && (
                        <button
                          className={`btn btn-small ${u.is_active ? "btn-danger" : ""}`}
                          onClick={() => update(u.id, { is_active: !u.is_active })}
                        >
                          {u.is_active ? "Deactivate" : "Reactivate"}
                        </button>
                      )}
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      )}
      {resetting && <ResetPassword user={resetting} onClose={() => setResetting(null)} />}
    </div>
  );
}
