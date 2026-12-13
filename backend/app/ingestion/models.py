"""Data structures shared by the ingestion pipeline."""

from dataclasses import asdict, dataclass


@dataclass
class Segment:
    """A piece of extracted text that shares one page and one section."""

    text: str
    page: int | None  # None for formats without pages (DOCX, TXT)
    section: str | None


@dataclass
class ChunkMetadata:
    document: str
    document_id: str
    page: int | None
    department: str
    section: str | None
    chunk_index: int
    effective_date: str | None = None  # ISO date (YYYY-MM-DD) the document applies from
    status: str = "active"             # "active" or "superseded"


@dataclass
class Chunk:
    chunk_id: str
    text: str
    metadata: ChunkMetadata

    def to_dict(self) -> dict:
        """Shape described in the blueprint: text + metadata."""
        return {"chunk_id": self.chunk_id, "text": self.text, "metadata": asdict(self.metadata)}


class IngestionError(Exception):
    """Raised for any problem with an uploaded file that the user should hear about."""

    def __init__(self, message: str, status_code: int = 400):
        super().__init__(message)
        self.message = message
        self.status_code = status_code
