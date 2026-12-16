# Enterprise RAG: a company knowledge assistant you can check

Ask a question about company policies and get an answer built only from the company's own
documents, with the exact passage behind every statement. When the documents don't hold the
answer, it says so instead of guessing.

<!-- demo screenshot: docs/images/demo.png -->

## What makes it different

- **Every claim is cited.** Each sentence links to an exact quote, with its section, page and
  effective date. Quotes are checked against the source text before the answer is shown.
- **It refuses instead of guessing.** "What was our revenue in 2025?" gets "insufficient
  evidence", not an invented number. A separate check asks whether the passages are enough
  before any answer is written.
- **It reports conflicts.** When two documents disagree (an HR policy allows 2 remote days a
  week, the remote work guidelines allow 3), both are shown side by side, and old policy
  versions are marked as superseded.
- **Permissions are built in.** Each employee searches only the documents their role and
  department allow; the filter runs inside the search, so hidden documents can't leak into
  answers.
- **It ignores hidden instructions.** Two sample documents contain planted "ignore your rules"
  text; the assistant does not follow it.

## Measured, not assumed

Tested on 101 questions: answerable, unanswerable, multi-document, conflicting, outdated and
prompt-injection cases (`data/eval/`, details in `docs/evaluation.md`). With Groq's
`openai/gpt-oss-120b`:

- 100 of 101 questions passed (0.99)
- Citation accuracy 1.0, conflict detection 1.0, injection resistance 1.0
- Refused every unanswerable question; wrongly refused 1 answerable question (1.4%)

Search alone finds the right section first for 92% of questions (hybrid search plus
re-ranking).

## How it works

Documents (PDF, Word, text) are split by section, embedded, and stored in Qdrant with their
permissions. A question goes through a LangGraph workflow: check the question, search
(semantic plus keyword), re-rank, check the evidence (rewrite the query and retry if weak),
write the answer with citations, verify the quotes and the claims, then answer or refuse.

Stack: FastAPI, LangGraph, Qdrant (hybrid search), sentence-transformers (embeddings and
re-ranking), Groq, PostgreSQL or SQLite, React. Also: login with roles, document upload,
user and department management, an admin dashboard and an audit log. 165 automated tests
(backend and frontend).

More in `docs/`: architecture, evaluation, security and deployment.

## Setup

Requirements: Python 3.11+, Node.js 20+. Docker is optional.

```bash
python3 -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate
pip install -r backend/requirements.txt
cp backend/.env.example backend/.env
```

Edit `backend/.env`: set `GROQ_API_KEY` (from console.groq.com) and `JWT_SECRET` (the file shows how to generate one).
Then choose where the data lives:

- **Without Docker** (simplest): set `DATABASE_URL=sqlite:///rag.db` and `QDRANT_URL=qdrant_data`. Both are
  created inside `backend/`. Only one program can use the `qdrant_data` folder at a time, so stop the app
  before running `seed_samples`.
- **With Docker**: keep the PostgreSQL and Qdrant addresses from the example file and run `docker compose up -d`.

Create the tables, the first administrator and the sample documents (from `backend/`):

```bash
cd backend
alembic upgrade head
python -m app.database.create_admin --email admin@example.com --name "Admin"
python -m app.ingestion.seed_samples
```

The first run downloads the embedding and reranking models (about 220 MB).

## Run

**One process** (website and API together on http://localhost:8000):

```bash
cd frontend && npm install && npm run build      # once, and after frontend changes
cd ../backend && uvicorn app.web:app
```

**Development** (the page reloads as you edit): run the API and the Vite dev server in two terminals,
then open http://localhost:5173. Vite forwards `/api/...` to the API.

```bash
cd backend && uvicorn app.main:app --reload
```

```bash
cd frontend && npm install && npm run dev
```

**Docker** (everything in containers, with PostgreSQL and Qdrant):

```bash
docker compose --profile app up -d --build
docker compose exec app python -m app.database.create_admin --email admin@example.com --name "Admin"
docker compose exec app python -m app.ingestion.seed_samples
```

Then open http://localhost:8000. See `docs/deployment.md` for running it on a server.

**Share from your computer** (free): a Cloudflare quick tunnel gives the running app a public
link, with a shared demo login. See `docs/share-from-pc.md`.

**Public demo**: a Hugging Face Space runs it with the sample documents and a shared demo
login (Docker Spaces need a Hugging Face PRO subscription). See `docs/huggingface.md`.

## Evaluation

The evaluation set (`data/eval/questions.jsonl`) has 101 questions over the 11 sample documents: answerable,
unanswerable, multi-document, conflicting, ambiguous, outdated and prompt-injection questions.
From `backend/`:

```bash
python -m app.evaluation.retrieval_eval      # search quality, no LLM needed
python -m app.evaluation.answer_eval         # full answers with Groq (resumable, see docs/evaluation.md)
```

## Tests

From the repository root (SQLite by default; set `TEST_DATABASE_URL` to run them on PostgreSQL):

```bash
pytest
```

From `frontend/`:

```bash
npm test
```

## Main API routes

The paths below are those of `app.main:app`; behind `app.web:app`, Docker and the Vite dev server they start with `/api`.

- `POST /auth/login`, `GET /auth/me`, `POST /auth/change-password`
- `GET /departments` (any logged-in user)
- Administrators: `GET/POST /users`, `PATCH /users/{id}`, `POST /departments`, `GET /admin/stats`, `GET /admin/audit-logs`
- Documents: `GET /documents` (only those you may read), `GET /documents/{id}`, `GET /documents/{id}/file`;
  administrators also `POST /documents` (upload), `PATCH /documents/{id}`, `PUT /documents/{id}/access`,
  `POST /documents/{id}/reindex`, `DELETE /documents/{id}`
- Chat: `POST /chat/ask`, `GET /chat/conversations`, `GET/DELETE /chat/conversations/{id}`, `POST /chat/messages/{id}/feedback`

Interactive API documentation: http://localhost:8000/docs (or `/api/docs` behind `app.web`).

## Layout

- `backend/` FastAPI app (api, ingestion, retrieval, rag, llm, database, security, evaluation); `app/web.py` serves the built website
- `frontend/` React web interface (see `frontend/README.md`)
- `data/sample_documents/` sample company documents (TXT, PDF, DOCX) and their metadata
- `data/eval/` evaluation questions and saved results
- `deploy/huggingface/` the two files of the Hugging Face Space (see `docs/huggingface.md`)
- `scripts/make_sample_documents.py` regenerates the PDF and DOCX samples
- `tests/` automated tests
- `docs/` architecture, evaluation, security and deployment notes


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

If you used a version before Phase 6, delete the old Qdrant collection (or set a new `QDRANT_COLLECTION`): the layout changed.
