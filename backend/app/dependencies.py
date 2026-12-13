"""Shared objects the routes depend on. Tests replace these with fakes."""

from functools import lru_cache

from app.config import get_settings
from app.ingestion.embeddings import Embedder, SentenceTransformerEmbedder
from app.retrieval.vector_store import VectorStore, make_client


@lru_cache
def get_embedder() -> Embedder:
    return SentenceTransformerEmbedder(get_settings().embedding_model)


@lru_cache
def get_vector_store() -> VectorStore:
    settings = get_settings()
    store = VectorStore(make_client(settings.qdrant_url), settings.qdrant_collection, get_embedder().dimension)
    store.ensure_collection()
    return store
