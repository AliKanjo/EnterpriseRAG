"""Shared objects the routes depend on. Tests replace these with fakes."""

from functools import lru_cache

from fastapi import HTTPException

from app.config import get_settings
from app.ingestion.embeddings import Embedder, SentenceTransformerEmbedder
from app.llm.client import GroqClient, LLMClient
from app.retrieval.reranker import CrossEncoderReranker, Reranker
from app.retrieval.vector_store import VectorStore, make_client


@lru_cache
def get_embedder() -> Embedder:
    return SentenceTransformerEmbedder(get_settings().embedding_model)


@lru_cache
def _load_reranker(model_name: str) -> Reranker:
    return CrossEncoderReranker(model_name)


def get_reranker() -> Reranker | None:
    settings = get_settings()
    return _load_reranker(settings.reranker_model) if settings.reranker_enabled else None


@lru_cache
def get_vector_store() -> VectorStore:
    settings = get_settings()
    store = VectorStore(make_client(settings.qdrant_url), settings.qdrant_collection, get_embedder().dimension)
    store.ensure_collection()
    return store


def get_llm() -> LLMClient:
    settings = get_settings()
    if not settings.groq_api_key:
        raise HTTPException(status_code=503, detail="The language model is not configured (GROQ_API_KEY).")
    return GroqClient(settings.groq_api_key, settings.groq_model)
