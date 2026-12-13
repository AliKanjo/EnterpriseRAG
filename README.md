# Enterprise RAG

An AI assistant that answers employee questions from internal company documents, with verifiable citations, and refuses to answer when the evidence is insufficient.

Status: Phase 2 (document ingestion): PDF, DOCX and TXT are extracted, cleaned and chunked with source metadata.

## Quick start

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r backend/requirements.txt
cp backend/.env.example backend/.env
cd backend && uvicorn app.main:app --reload
```

Then open http://localhost:8000/health and http://localhost:8000/docs.

Start Qdrant and PostgreSQL (needed from Phase 3):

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

## Try the ingestion (Phase 2)

With the server running, upload a document and see its chunks and metadata:

```bash
curl -F "file=@data/sample_documents/HR_Policy_2026.txt" -F "department=HR" http://localhost:8000/documents/upload
```

Uploads are not stored in a database or searchable yet (Phases 3 and 8); the endpoint is also unauthenticated until Phase 8.
