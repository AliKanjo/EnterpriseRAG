// Small wrapper around fetch: adds the login token, turns errors into ApiError,
// and tells the app when the session has expired.

const BASE = import.meta.env.VITE_API_URL ?? "/api";
const TOKEN_KEY = "rag_token";

// The token is kept in sessionStorage: it survives a page reload but not closing the tab.
let token = sessionStorage.getItem(TOKEN_KEY);
let onUnauthorized = () => {};

export function setToken(value) {
  token = value;
  if (value) sessionStorage.setItem(TOKEN_KEY, value);
  else sessionStorage.removeItem(TOKEN_KEY);
}

export function hasToken() {
  return Boolean(token);
}

export function setUnauthorizedHandler(handler) {
  onUnauthorized = handler;
}

export class ApiError extends Error {
  constructor(status, message) {
    super(message);
    this.status = status;
  }
}

// FastAPI errors: {"detail": "text"} or, for validation errors, {"detail": [{msg, loc}, ...]}.
export function errorMessage(body, status) {
  const detail = body?.detail;
  if (typeof detail === "string") return detail;
  if (Array.isArray(detail) && detail.length) {
    return detail
      .map((d) => {
        const field = Array.isArray(d.loc) ? d.loc.filter((p) => p !== "body").join(".") : "";
        return field ? `${field}: ${d.msg}` : d.msg;
      })
      .join("; ");
  }
  return `Request failed (${status}).`;
}

export async function request(path, { method = "GET", json, form, raw = false } = {}) {
  const headers = {};
  if (token) headers.Authorization = `Bearer ${token}`;
  let body;
  if (json !== undefined) {
    headers["Content-Type"] = "application/json";
    body = JSON.stringify(json);
  } else if (form !== undefined) {
    body = form; // FormData or URLSearchParams: the browser sets the content type
  }

  let response;
  try {
    response = await fetch(`${BASE}${path}`, { method, headers, body });
  } catch {
    throw new ApiError(0, "Cannot reach the server. Check your connection and try again.");
  }

  if (response.status === 401 && token) {
    setToken(null);
    onUnauthorized();
  }
  if (!response.ok) {
    const data = await response.json().catch(() => null);
    throw new ApiError(response.status, errorMessage(data, response.status));
  }
  if (raw) return response;
  if (response.status === 204) return null;
  return response.json();
}

const enc = encodeURIComponent;

export const api = {
  // auth
  login: (email, password) =>
    request("/auth/login", { method: "POST", form: new URLSearchParams({ username: email, password }) }),
  me: () => request("/auth/me"),
  demoLogin: () => request("/auth/demo-login"),
  changePassword: (current_password, new_password) =>
    request("/auth/change-password", { method: "POST", json: { current_password, new_password } }),

  // chat
  ask: (question, conversationId, department) =>
    request("/chat/ask", {
      method: "POST",
      json: {
        question,
        ...(conversationId ? { conversation_id: conversationId } : {}),
        ...(department ? { department } : {}),
      },
    }),
  conversations: () => request("/chat/conversations"),
  conversation: (id) => request(`/chat/conversations/${enc(id)}`),
  deleteConversation: (id) => request(`/chat/conversations/${enc(id)}`, { method: "DELETE" }),
  feedback: (messageId, rating, comment) =>
    request(`/chat/messages/${messageId}/feedback`, { method: "POST", json: { rating, comment: comment || null } }),

  // documents
  documents: () => request("/documents"),
  uploadDocument: (formData) => request("/documents", { method: "POST", form: formData }),
  updateDocument: (id, changes) => request(`/documents/${enc(id)}`, { method: "PATCH", json: changes }),
  deleteDocument: (id) => request(`/documents/${enc(id)}`, { method: "DELETE" }),
  reindexDocument: (id) => request(`/documents/${enc(id)}/reindex`, { method: "POST" }),
  documentAccess: (id) => request(`/documents/${enc(id)}/access`),
  setDocumentAccess: (id, grants) => request(`/documents/${enc(id)}/access`, { method: "PUT", json: grants }),
  documentFile: (id) => request(`/documents/${enc(id)}/file`, { raw: true }),

  // people
  departments: () => request("/departments"),
  createDepartment: (name) => request("/departments", { method: "POST", json: { name } }),
  users: () => request("/users"),
  createUser: (user) => request("/users", { method: "POST", json: user }),
  updateUser: (id, changes) => request(`/users/${id}`, { method: "PATCH", json: changes }),

  // admin
  stats: () => request("/admin/stats"),
  auditLogs: ({ limit = 50, offset = 0, action } = {}) =>
    request(`/admin/audit-logs?limit=${limit}&offset=${offset}${action ? `&action=${enc(action)}` : ""}`),
};

// Opens a stored document in a new tab. The file needs the login token, so it is
// downloaded with fetch and shown from a temporary blob URL. PDFs jump to the cited page.
export async function openDocument(documentId, page) {
  const tab = window.open("", "_blank");
  try {
    const response = await api.documentFile(documentId);
    const url = URL.createObjectURL(await response.blob());
    const target = page ? `${url}#page=${page}` : url;
    if (tab) tab.location.href = target;
    else window.location.assign(target);
    setTimeout(() => URL.revokeObjectURL(url), 60_000);
  } catch (error) {
    tab?.close();
    throw error;
  }
}
