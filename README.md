# Enterprise RAG

An AI assistant that answers employee questions from internal company documents, with verifiable citations, and refuses to answer when the evidence is insufficient.

Status: Phase 1 (project setup).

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
