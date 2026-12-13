# Frontend

React web interface for the Enterprise RAG assistant (Vite, React 19, React Router).

## Run

```bash
npm install
npm run dev      # http://localhost:5173, forwards /api to the backend on :8000
npm test         # unit tests (Vitest + Testing Library)
npm run build    # production files in dist/
```

Settings:

- `BACKEND_URL` (dev server only): where `/api` requests go. Default `http://localhost:8000`.
- `VITE_API_URL` (build time): the API address the browser calls. Default `/api`, which needs a
  reverse proxy in front of both; set it to the API's full address otherwise, and add the site to the
  backend's `CORS_ORIGINS`.

## Pages

- **Login**: e-mail and password. The token is kept in `sessionStorage`, so it ends when the tab closes;
  any 401 sends the user back to this page.
- **Chat** (everyone): conversation history, example questions and an optional department filter.
  Each answer shows:
  - its claims, each with numbered citation chips;
  - a "Supported" or "Insufficient evidence" badge;
  - warnings and conflicting sources;
  - the supporting sources, each with its quote, page, section and effective date (superseded ones marked), and a button to open the original file;
  - a "How this answer was checked" panel with the pipeline steps and retrieval scores;
  - a copy button and helpful / not helpful feedback.
- **Documents**: everyone sees the documents they may read and can open them. Administrators also upload
  (department, visibility, effective date, status), edit, set extra access, re-index and delete. The
  list refreshes itself while a document is being processed.
- **Dashboard** (administrators): document, user, question, refusal and feedback counts, and the
  activity log with a filter by action.
- **Users** (administrators): add employees and departments, change role or department, reset
  passwords, deactivate accounts.

Hiding admin pages in the browser is only for convenience: the backend checks every request.

## Code layout

- `src/services/api.js`: every backend call, the token, and error messages.
- `src/services/auth.jsx`: the logged-in user (`useAuth`) and the `RequireAuth` route guard.
- `src/components/AnswerCard.jsx`: how one answer and its sources are shown.
- `src/pages/`: one file per page.
