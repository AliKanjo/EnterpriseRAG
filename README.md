# Enterprise RAG

An AI assistant that answers employee questions from internal company documents, with verifiable citations, and refuses to answer when the evidence is insufficient.

Status: Phase 9 (web interface): a React app for chat with citations, document management, users and an admin dashboard, on top of the Phase 8 backend (login, roles, document-level permissions enforced inside retrieval, history, feedback and audit logs).

## Quick start

Requirements: Python 3.11+, Docker (for PostgreSQL and Qdrant).

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r backend/requirements.txt
cp backend/.env.example backend/.env
```

Edit `backend/.env`: set `JWT_SECRET` (the file shows how to generate one) and `GROQ_API_KEY`.

### Without Docker

If Docker is not installed, use SQLite and a local Qdrant folder instead. In `backend/.env` set:

```
DATABASE_URL=sqlite:///rag.db
QDRANT_URL=qdrant_data
```

Skip `docker compose up -d` and continue with the next step; both are created inside `backend/`.
Only one program can use the `qdrant_data` folder at a time, so stop the API before running
`seed_samples`. PostgreSQL and a Qdrant server are recommended for real use.

### With Docker

Start PostgreSQL and Qdrant:

```bash
docker compose up -d
```

Create the tables, the first administrator and the sample documents (from `backend/`):

```bash
cd backend
alembic upgrade head
python -m app.database.create_admin --email admin@example.com --name "Admin"
python -m app.ingestion.seed_samples
```

Start the API:

```bash
uvicorn app.main:app --reload
```

Open http://localhost:8000/docs, click "Authorize" and log in with the administrator's e-mail and password.

Start the web interface (Node.js 20+), in a second terminal:

```bash
cd frontend
npm install
npm run dev
```

Open http://localhost:5173 and log in. In development Vite forwards `/api/...` to the backend at
http://localhost:8000 (set `BACKEND_URL` to change it), so no CORS setup is needed.
For a production build, run `npm run build` and serve `frontend/dist/`; set `VITE_API_URL` before
building if the API is on another address, and add the site's address to `CORS_ORIGINS`.

Run the tests from the repository root (SQLite by default; set `TEST_DATABASE_URL` to run them on PostgreSQL):

```bash
pytest
```

Frontend tests (from `frontend/`):

```bash
npm test
```

## Main API routes

- `POST /auth/login`, `GET /auth/me`, `POST /auth/change-password`
- `GET /departments` (any logged-in user)
- Administrators: `GET/POST /users`, `PATCH /users/{id}`, `POST /departments`, `GET /admin/stats`, `GET /admin/audit-logs`
- Documents: `GET /documents` (only those you may read), `GET /documents/{id}`, `GET /documents/{id}/file`;
  administrators also `POST /documents` (upload), `PATCH /documents/{id}`, `PUT /documents/{id}/access`,
  `POST /documents/{id}/reindex`, `DELETE /documents/{id}`
- Chat: `POST /chat/ask`, `GET /chat/conversations`, `GET/DELETE /chat/conversations/{id}`, `POST /chat/messages/{id}/feedback`

See `docs/security.md` for how login, roles and document permissions work.

## Layout

- `backend/` FastAPI app (api, ingestion, retrieval, rag, database, security, evaluation)
- `frontend/` React web interface (see `frontend/README.md`)
- `data/sample_documents/` sample company documents
- `tests/` automated tests
- `docs/` architecture and evaluation notes


## Ask a question

With a token from `/auth/login`:

```bash
curl -X POST http://localhost:8000/chat/ask -H "Authorization: Bearer TOKEN" -H "Content-Type: application/json" -d '{"question": "How many annual leave days do full-time employees get?"}'
```

The response has `conversation_id`, `message_id` and `answer`. `answer` holds `status` (`answered` or
`insufficient_evidence`), `answer`, `claims` (each sentence with its citations), `citations`, `conflicts`,
`warnings`, the retrieved `sources` and the workflow `steps`. Only documents you may read are searched.

Upload a document (administrator), choosing its department, visibility (`company`, `department` or `restricted`),
effective date and status:

```bash
curl -X POST http://localhost:8000/documents -H "Authorization: Bearer TOKEN" -F "file=@policy.pdf" -F "department_id=1" -F "visibility=department" -F "effective_date=2026-01-01"
```

The first upload downloads the embedding model (about 130 MB); the first question downloads the reranker (about 90 MB).
If you used a version before Phase 6, delete the old Qdrant collection (or set a new `QDRANT_COLLECTION`): the layout changed.
