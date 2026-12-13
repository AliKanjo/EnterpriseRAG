"""Document processing that runs after an upload, outside the request."""

import logging
from datetime import date
from pathlib import Path

from sqlalchemy.orm import Session, sessionmaker

from app.config import get_settings
from app.database.models import Document
from app.ingestion.embeddings import Embedder
from app.ingestion.models import IngestionError
from app.ingestion.pipeline import ingest_file
from app.retrieval.indexing import index_document
from app.retrieval.vector_store import VectorStore

log = logging.getLogger(__name__)
REPOSITORY = Path(__file__).resolve().parents[3]


def upload_dir() -> Path:
    configured = get_settings().upload_dir
    path = Path(configured) if configured else REPOSITORY / "uploads"
    path.mkdir(parents=True, exist_ok=True)
    return path


def stored_path(document: Document) -> Path:
    """The file name on disk is built from the id only, never from user input."""
    return upload_dir() / f"{document.id}{document.extension}"


def parse_date(value: str | None) -> str | None:
    """YYYY-MM-DD or nothing. Raises ValueError otherwise."""
    if value is None or not value.strip():
        return None
    return date.fromisoformat(value.strip()).isoformat()


def process_document(
    document_id: str, session_factory: sessionmaker[Session], embedder: Embedder, store: VectorStore
) -> None:
    """Extract, chunk, embed and index one document, recording progress in PostgreSQL."""
    with session_factory() as db:
        document = db.get(Document, document_id)
        if document is None:
            return
        document.processing_status = "processing"
        document.processing_error = None
        db.commit()
        try:
            chunks = ingest_file(
                stored_path(document), document=document.filename, document_id=document.id,
                department=document.department.name, effective_date=document.effective_date,
                status=document.status,
            )
            document.chunk_count = index_document(chunks, embedder, store)
            document.processing_status = "indexed"
        except IngestionError as exc:
            document.processing_status = "failed"
            document.processing_error = exc.message
        except Exception:
            log.exception("Processing of %s failed", document_id)
            document.processing_status = "failed"
            document.processing_error = "Processing failed because of an internal error."
        db.commit()
