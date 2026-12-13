"""Document routes. Authentication and admin-only access are added in Phase 8."""

import re
import uuid
from datetime import date
from pathlib import Path
from typing import Literal

from fastapi import APIRouter, Depends, Form, HTTPException, UploadFile
from pydantic import BaseModel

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
DocumentStatus = Literal["active", "superseded"]


def _parse_date(value: str | None) -> str | None:
    """Accept YYYY-MM-DD or nothing; return it normalised."""
    if value is None or not value.strip():
        return None
    try:
        return date.fromisoformat(value.strip()).isoformat()
    except ValueError as exc:
        raise HTTPException(status_code=422, detail="effective_date must be YYYY-MM-DD.") from exc


@router.post("/upload")
async def upload_document(
    file: UploadFile,
    department: str = Form(...),
    effective_date: str | None = Form(default=None),
    status: DocumentStatus = Form(default="active"),
    embedder: Embedder = Depends(get_embedder),
    store: VectorStore = Depends(get_vector_store),
) -> dict:
    settings = get_settings()
    department = department.strip()
    if not department or len(department) > 50:
        raise HTTPException(status_code=422, detail="Department is required (max 50 characters).")
    effective_date = _parse_date(effective_date)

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
        chunks = ingest_file(
            stored, document=display_name, document_id=document_id, department=department,
            effective_date=effective_date, status=status,
        )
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
        "effective_date": effective_date,
        "status": status,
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


class MetadataUpdate(BaseModel):
    status: DocumentStatus | None = None
    effective_date: str | None = None


@router.patch("/{document_id}/metadata")
def update_metadata(
    document_id: str, update: MetadataUpdate, store: VectorStore = Depends(get_vector_store)
) -> dict:
    """Mark a document superseded (or active again) or change its effective date, without re-uploading."""
    if not _DOCUMENT_ID.match(document_id):
        raise HTTPException(status_code=422, detail="Invalid document id.")
    values: dict = {}
    if update.status is not None:
        values["status"] = update.status
    if update.effective_date is not None:
        values["effective_date"] = _parse_date(update.effective_date)
    if not values:
        raise HTTPException(status_code=422, detail="Nothing to update.")
    if store.count_document(document_id) == 0:
        raise HTTPException(status_code=404, detail="Document not found.")
    store.set_document_metadata(document_id, **values)
    return {"document_id": document_id, **values}
