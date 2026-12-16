import hashlib
import math
import os
import re
import sys
from pathlib import Path

import pytest
from sqlalchemy import create_engine, event
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

# Make `import app...` work when running pytest from the repository root.
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "backend"))

from app.config import get_settings  # noqa: E402
from app.database.models import Base, Department, Document, User  # noqa: E402
from app.database.session import get_db  # noqa: E402
from app.dependencies import get_embedder, get_reranker, get_vector_store  # noqa: E402
from app.main import app  # noqa: E402
from app.retrieval.vector_store import VectorStore, make_client  # noqa: E402
from app.security.passwords import hash_password  # noqa: E402
from app.security.rate_limit import login_limiter, question_limiter  # noqa: E402
from app.security.tokens import create_access_token  # noqa: E402

PASSWORD = "Correct-Horse-42"
_HASH = hash_password(PASSWORD)  # hashing is slow on purpose; do it once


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


@pytest.fixture
def session_factory():
    """A fresh database per test: SQLite in memory, or PostgreSQL if TEST_DATABASE_URL is set."""
    url = os.environ.get("TEST_DATABASE_URL")
    if url:
        engine = create_engine(url)
        Base.metadata.drop_all(engine)
    else:
        engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)

        @event.listens_for(engine, "connect")
        def _foreign_keys(connection, _):
            connection.execute("PRAGMA foreign_keys=ON")

    Base.metadata.create_all(engine)
    yield sessionmaker(bind=engine, expire_on_commit=False)
    Base.metadata.drop_all(engine)
    engine.dispose()


@pytest.fixture
def db(session_factory):
    with session_factory() as session:
        yield session


@pytest.fixture(autouse=True)
def _override_dependencies(fake_embedder, memory_store, session_factory, tmp_path, monkeypatch):
    """API tests never load real models, need no Qdrant server and use a throwaway database."""

    def _get_db():
        with session_factory() as session:
            yield session

    app.dependency_overrides[get_embedder] = lambda: fake_embedder
    app.dependency_overrides[get_vector_store] = lambda: memory_store
    app.dependency_overrides[get_reranker] = lambda: None
    app.dependency_overrides[get_db] = _get_db
    monkeypatch.setattr("app.api.documents.get_session_factory", lambda: session_factory)
    monkeypatch.setattr(get_settings(), "upload_dir", str(tmp_path / "uploads"))
    login_limiter._failures.clear()
    question_limiter._failures.clear()
    yield
    app.dependency_overrides.clear()


# ---------- people and documents ----------

@pytest.fixture
def departments(db) -> dict[str, Department]:
    items = {name: Department(name=name) for name in ("HR", "Finance", "IT")}
    db.add_all(items.values())
    db.commit()
    return items


def make_user(db, email: str, *, role: str = "employee", department: Department | None = None,
              active: bool = True) -> User:
    user = User(email=email, full_name=email.split("@")[0], password_hash=_HASH, role=role,
                department_id=department.id if department else None, is_active=active)
    db.add(user)
    db.commit()
    return user


def auth(user: User) -> dict[str, str]:
    return {"Authorization": f"Bearer {create_access_token(user.id)}"}


@pytest.fixture
def admin(db) -> User:
    return make_user(db, "admin@acme.example", role="admin")


@pytest.fixture
def hr_user(db, departments) -> User:
    return make_user(db, "hana@acme.example", department=departments["HR"])


@pytest.fixture
def finance_user(db, departments) -> User:
    return make_user(db, "fadi@acme.example", department=departments["Finance"])


def register_document(db, document_id: str, department: Department, *, visibility: str = "department",
                      filename: str | None = None, status: str = "active") -> Document:
    document = Document(id=document_id, filename=filename or f"{document_id}.txt", extension=".txt",
                        department_id=department.id, visibility=visibility, status=status,
                        processing_status="indexed")
    db.add(document)
    db.commit()
    return document
