"""Index and re-index documents."""

from app.ingestion.embeddings import Embedder
from app.ingestion.models import Chunk
from app.retrieval.vector_store import VectorStore


def index_document(chunks: list[Chunk], embedder: Embedder, store: VectorStore) -> int:
    """Embed the chunks of one document and store them. Returns how many were stored.

    Old chunks of the same document are removed first, so calling this again for a
    changed file replaces the old version instead of leaving stale chunks behind.
    """
    if not chunks:
        return 0
    document_ids = {chunk.metadata.document_id for chunk in chunks}
    if len(document_ids) != 1:
        raise ValueError("index_document expects the chunks of exactly one document")
    vectors = embedder.embed_documents([chunk.text for chunk in chunks])
    store.delete_document(document_ids.pop())
    store.upsert_chunks(chunks, vectors)
    return len(chunks)
