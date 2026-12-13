# Enterprise RAG

An AI assistant that answers employee questions from internal company documents, with verifiable citations, and refuses to answer when the evidence is insufficient.

Status: Phase 7 (citations and reliability): independent evidence check, per-claim citation and support checks, conflict reporting, outdated-document handling and prompt-injection tests.

## Quick start

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r backend/requirements.txt
cp backend/.env.example backend/.env
cd backend && uvicorn app.main:app --reload
```

Then open http://localhost:8000/health and http://localhost:8000/docs.

Start Qdrant and PostgreSQL (Qdrant is needed from Phase 3; set `QDRANT_URL=:memory:` in `.env` to try things without Docker, data is then lost on restart):

```bash
docker compose up -d
```

Run tests from the repository root:

```bash
pytest
```

## Layout

- `backend/` FastAPI app (api, ingestion, retrieval, rag, database, security, evaluation)
- `frontend/` React app (Phase 9)
- `data/sample_documents/` sample company documents
- `tests/` automated tests
- `docs/` architecture and evaluation notes

## Try ingestion and indexing

With the server running, upload a document; it is chunked, embedded and stored in Qdrant:

```bash
curl -F "file=@data/sample_documents/HR_Policy_2026.txt" -F "department=HR" http://localhost:8000/documents/upload
```

Delete it again (removes its vectors and stored file):

```bash
curl -X DELETE http://localhost:8000/documents/DOCUMENT_ID
```

The first upload downloads the embedding model (about 130 MB); the first question downloads the reranker (about 90 MB).
If you used an earlier version, delete the old Qdrant collection (or set a new `QDRANT_COLLECTION`) and upload the documents again: Phase 6 changed the collection layout. The document routes are unauthenticated until Phase 8.

## Load the sample documents

From `backend/`, with Qdrant running (or `QDRANT_URL=:memory:` for a throwaway run):

```bash
python -m app.ingestion.seed_samples
```

When uploading your own documents you can pass `effective_date` (YYYY-MM-DD) and `status` (`active` or `superseded`) as form fields, or change them later:

```bash
curl -X PATCH http://localhost:8000/documents/DOCUMENT_ID/metadata -H "Content-Type: application/json" -d '{"status": "superseded"}'
```

## Ask a question

Set `GROQ_API_KEY` in `backend/.env`, then:

```bash
curl -X POST http://localhost:8000/chat/ask -H "Content-Type: application/json" -d '{"question": "How many annual leave days do full-time employees get?"}'
```

The answer has `status` (`answered` or `insufficient_evidence`), `answer`, `claims` (each sentence with its citations), `citations` (document, page, section, quote, effective date, status), `conflicts`, `warnings` and the retrieved `sources`.
Until Phase 8, every indexed document is visible in development, and `/chat/ask` is refused when `ENVIRONMENT` is not `development`.

Run only the fast tests (skips the one that loads the real model):

```bash
pytest -m "not slow"
```
