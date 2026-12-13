from pathlib import Path

import pytest

from app.ingestion.models import Chunk, ChunkMetadata
from app.ingestion.pipeline import ingest_file
from app.retrieval.indexing import index_document
from app.retrieval.vector_store import VectorStore, make_client, point_id
from app.security.access import AccessScope

SAMPLE = Path(__file__).resolve().parent.parent / "data" / "sample_documents" / "HR_Policy_2026.txt"


def _chunk(document_id: str, index: int, text: str, department: str = "HR") -> Chunk:
    return Chunk(
        chunk_id=f"{document_id}_c{index:04d}",
        text=text,
        metadata=ChunkMetadata(
            document=f"{document_id}.pdf", document_id=document_id, page=index + 1,
            department=department, section="Test", chunk_index=index,
        ),
    )


def test_point_id_is_stable():
    assert point_id("doc_1_c0000") == point_id("doc_1_c0000")
    assert point_id("doc_1_c0000") != point_id("doc_1_c0001")


def test_search_returns_text_and_metadata(memory_store, fake_embedder):
    index_document([_chunk("doc_hr", 0, "annual leave days for employees")], fake_embedder, memory_store)
    hits = memory_store.search(
        fake_embedder.embed_query("annual leave"), AccessScope.for_documents("u1", {"doc_hr"})
    )
    assert hits[0].chunk_id == "doc_hr_c0000"
    assert hits[0].text == "annual leave days for employees"
    assert hits[0].page == 1 and hits[0].document == "doc_hr.pdf"


def test_search_never_returns_unauthorised_documents(memory_store, fake_embedder):
    index_document([_chunk("doc_hr", 0, "annual leave policy")], fake_embedder, memory_store)
    index_document([_chunk("doc_fin", 0, "annual leave policy", "Finance")], fake_embedder, memory_store)
    scope = AccessScope.for_documents("u1", {"doc_hr"})
    hits = memory_store.search(fake_embedder.embed_query("annual leave policy"), scope, top_k=10)
    assert {h.document_id for h in hits} == {"doc_hr"}


def test_empty_scope_returns_nothing(memory_store, fake_embedder):
    index_document([_chunk("doc_hr", 0, "annual leave policy")], fake_embedder, memory_store)
    assert memory_store.search(fake_embedder.embed_query("leave"), AccessScope.for_documents("u1", set())) == []


def test_department_filter(memory_store, fake_embedder):
    index_document([_chunk("doc_hr", 0, "expense rules")], fake_embedder, memory_store)
    index_document([_chunk("doc_fin", 0, "expense rules", "Finance")], fake_embedder, memory_store)
    scope = AccessScope.for_documents("u1", {"doc_hr", "doc_fin"})
    hits = memory_store.search(fake_embedder.embed_query("expense"), scope, department="Finance")
    assert [h.document_id for h in hits] == ["doc_fin"]


def test_reindex_replaces_old_chunks(memory_store, fake_embedder):
    index_document([_chunk("doc_hr", i, f"old text {i}") for i in range(3)], fake_embedder, memory_store)
    index_document([_chunk("doc_hr", 0, "new text")], fake_embedder, memory_store)
    assert memory_store.count_document("doc_hr") == 1


def test_delete_document(memory_store, fake_embedder):
    index_document([_chunk("doc_hr", 0, "text one"), _chunk("doc_hr", 1, "text two")], fake_embedder, memory_store)
    memory_store.delete_document("doc_hr")
    assert memory_store.count_document("doc_hr") == 0


def test_index_document_rejects_mixed_documents(memory_store, fake_embedder):
    with pytest.raises(ValueError):
        index_document([_chunk("a", 0, "x"), _chunk("b", 0, "y")], fake_embedder, memory_store)


def test_dimension_mismatch_is_detected(memory_store):
    other = VectorStore(memory_store.client, memory_store.collection, dimension=8)
    with pytest.raises(RuntimeError):
        other.ensure_collection()


@pytest.mark.slow
def test_real_model_finds_answer_without_shared_words():
    """Semantic search: the question says 'vacation', the policy says 'annual leave'."""
    embeddings = pytest.importorskip("app.ingestion.embeddings")
    try:
        embedder = embeddings.SentenceTransformerEmbedder()
    except Exception as exc:  # no network or model unavailable
        pytest.skip(f"embedding model unavailable: {exc}")
    store = VectorStore(make_client(":memory:"), "real", embedder.dimension)
    store.ensure_collection()
    chunks = ingest_file(SAMPLE, document="HR_Policy_2026.txt", document_id="doc_001", department="HR")
    index_document(chunks, embedder, store)

    scope = AccessScope.for_documents("u1", {"doc_001"})
    hits = store.search(embedder.embed_query("Can I take a vacation after working for six months?"), scope, top_k=3)
    assert hits[0].section == "4.2 Annual Leave"

    hits = store.search(embedder.embed_query("How many days can I stay home when I am ill?"), scope, top_k=3)
    assert hits[0].section == "4.3 Sick Leave"


def test_folder_mode_keeps_vectors_between_runs(tmp_path, fake_embedder):
    folder = str(tmp_path / "qdrant_data")
    embedder = fake_embedder
    store = VectorStore(make_client(folder), "chunks", embedder.dimension)
    store.ensure_collection()
    chunk = Chunk(chunk_id="doc_a_c0000", text="Annual leave is 20 days.",
                  metadata=ChunkMetadata(document="a.txt", document_id="doc_a", page=None, department="HR",
                                         section=None, chunk_index=0))
    index_document([chunk], embedder, store)
    store.client.close()

    reopened = VectorStore(make_client(folder), "chunks", embedder.dimension)
    assert reopened.list_document_ids() == {"doc_a"}
    reopened.client.close()
