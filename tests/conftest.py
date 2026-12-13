import hashlib
import math
import re
import sys
from pathlib import Path

import pytest

# Make `import app...` work when running pytest from the repository root.
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "backend"))

from app.dependencies import get_embedder, get_vector_store  # noqa: E402
from app.main import app  # noqa: E402
from app.retrieval.vector_store import VectorStore, make_client  # noqa: E402


class FakeEmbedder:
    """Fast, deterministic stand-in for the real model: a hashed bag of words.

    Texts that share words get similar vectors, which is enough to test the
    plumbing (storage, filters, deletion) without downloading a model.
    """

    dimension = 64

    def _vector(self, text: str) -> list[float]:
        vector = [0.0] * self.dimension
        for word in re.findall(r"[a-z0-9]+", text.lower()):
            vector[int(hashlib.md5(word.encode()).hexdigest(), 16) % self.dimension] += 1.0
        norm = math.sqrt(sum(v * v for v in vector)) or 1.0
        return [v / norm for v in vector]

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        return [self._vector(t) for t in texts]

    def embed_query(self, text: str) -> list[float]:
        return self._vector(text)


@pytest.fixture
def fake_embedder() -> FakeEmbedder:
    return FakeEmbedder()


@pytest.fixture
def memory_store(fake_embedder) -> VectorStore:
    store = VectorStore(make_client(":memory:"), "test_chunks", fake_embedder.dimension)
    store.ensure_collection()
    return store


@pytest.fixture(autouse=True)
def _override_dependencies(fake_embedder, memory_store):
    """API tests never load the real model or need a Qdrant server."""
    app.dependency_overrides[get_embedder] = lambda: fake_embedder
    app.dependency_overrides[get_vector_store] = lambda: memory_store
    yield
    app.dependency_overrides.clear()


@pytest.fixture(autouse=True)
def _no_real_reranker():
    """API tests run without the cross-encoder unless a test adds one."""
    from app.dependencies import get_reranker

    app.dependency_overrides[get_reranker] = lambda: None
    yield
