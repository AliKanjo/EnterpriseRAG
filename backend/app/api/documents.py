"""Document routes. Authentication and admin-only access are added in Phase 8."""

import re
import uuid
from pathlib import Path

from fastapi import APIRouter, Depends, Form, HTTPException, UploadFile

from app.config import get_settings
from app.dependencies import get_embedder, get_vector_store
from app.ingestion.embeddings import Embedder
from app.ingestion.models import IngestionError
from app.ingestion.pipeline import ingest_file
from app.ingestion.validation import safe_filename, validate_content, validate_extension
from app.retrieval.indexing import index_document
from app.retrieval.vector_store import VectorStore

router = APIRouter(prefix="/documents", tags=["documents"])

UPLOAD_DIR = Path(__file__).resolve().parents[3] / "uploads"
_DOCUMENT_ID = re.compile(r"^doc_[0-9a-f]{12}$")


@router.post("/upload")
async def upload_document(
    file: UploadFile,
    department: str = Form(...),
    embedder: Embedder = Depends(get_embedder),
    store: VectorStore = Depends(get_vector_store),
) -> dict:
    settings = get_settings()
    department = department.strip()
    if not department or len(department) > 50:
        raise HTTPException(status_code=422, detail="Department is required (max 50 characters).")

    display_name = safe_filename(file.filename or "document")
    try:
        extension = validate_extension(display_name)
    except IngestionError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc

    # The stored name never contains user input, so it cannot escape the folder.
    document_id = f"doc_{uuid.uuid4().hex[:12]}"
    UPLOAD_DIR.mkdir(exist_ok=True)
    stored = UPLOAD_DIR / f"{document_id}{extension}"

    limit = settings.max_upload_mb * 1024 * 1024
    size = 0
    try:
        with stored.open("wb") as out:
            while block := await file.read(1024 * 1024):
                size += len(block)
                if size > limit:
                    raise HTTPException(
                        status_code=413, detail=f"File is larger than {settings.max_upload_mb} MB."
                    )
                out.write(block)
        validate_content(stored, extension)
        chunks = ingest_file(stored, document=display_name, document_id=document_id, department=department)
        indexed = index_document(chunks, embedder, store)
    except IngestionError as exc:
        stored.unlink(missing_ok=True)
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc
    except HTTPException:
        stored.unlink(missing_ok=True)
        raise
    except Exception:
        # For example Qdrant is down: do not keep a file that was never indexed.
        stored.unlink(missing_ok=True)
        raise

    return {
        "document_id": document_id,
        "document": display_name,
        "department": department,
        "chunk_count": len(chunks),
        "indexed_count": indexed,
        "preview": [chunk.to_dict() for chunk in chunks[:3]],
    }


@router.delete("/{document_id}")
def delete_document(document_id: str, store: VectorStore = Depends(get_vector_store)) -> dict:
    """Remove a document's vectors and its stored file."""
    if not _DOCUMENT_ID.match(document_id):
        raise HTTPException(status_code=422, detail="Invalid document id.")
    files = list(UPLOAD_DIR.glob(f"{document_id}.*")) if UPLOAD_DIR.exists() else []
    vectors = store.count_document(document_id)
    if not files and vectors == 0:
        raise HTTPException(status_code=404, detail="Document not found.")
    store.delete_document(document_id)
    for path in files:
        path.unlink(missing_ok=True)
    return {"document_id": document_id, "deleted_chunks": vectors}
