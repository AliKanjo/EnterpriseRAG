"""One call that turns a stored file into chunks."""

from pathlib import Path

from app.ingestion.chunking import chunk_segments
from app.ingestion.loaders import load_document
from app.ingestion.models import Chunk


def ingest_file(path: Path, *, document: str, document_id: str, department: str) -> list[Chunk]:
    segments = load_document(path)
    return chunk_segments(segments, document=document, document_id=document_id, department=department)
