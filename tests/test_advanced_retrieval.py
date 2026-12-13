import pytest
from qdrant_client import models

from app.rag.graph import build_graph
from app.rag.nodes import RagNodes, _round_robin
from app.retrieval import sparse
from app.retrieval.indexing import index_document
from app.retrieval.vector_store import SearchHit, VectorStore, make_client
from app.security.access import AccessScope

from tests.test_rag_graph import SequenceLLM
from tests.test_vector_store import _chunk


class WordReranker:
    """Fake cross-encoder: a passage is relevant if it contains the query's last word."""

    def score(self, query, passages):
        word = query.lower().split()[-1]
        return [0.9 if word in p.lower() else 0.1 for p in passages]


# ---------- sparse vectors ----------

def test_sparse_tokens_drop_stopwords_and_plurals():
    assert sparse.tokens("How many days of leave do the employees get?") == ["many", "day", "leave", "employee", "get"]
    assert "security@acme.example" in sparse.tokens("Forward to security@acme.example now")


def test_sparse_encoding_is_stable_and_sorted():
    indices, values = sparse.encode_document("leave leave days")
    assert indices == sorted(indices) and len(indices) == 2
    assert sparse.encode_query("leave days") == sparse.encode_query("days leave")


# ---------- hybrid search ----------

def test_hybrid_search_respects_scope_and_department(memory_store, fake_embedder):
    index_document([_chunk("doc_hr", 0, "help desk extension 4400")], fake_embedder, memory_store)
    index_document([_chunk("doc_fin", 0, "help desk extension 4400", "Finance")], fake_embedder, memory_store)
    vector = fake_embedder.embed_query("extension 4400")

    only_hr = AccessScope.for_documents("u", {"doc_hr"})
    hits = memory_store.search(vector, only_hr, top_k=10, query_text="extension 4400")
    assert {h.document_id for h in hits} == {"doc_hr"}

    both = AccessScope.for_documents("u", {"doc_hr", "doc_fin"})
    hits = memory_store.search(vector, both, top_k=10, department="Finance", query_text="extension 4400")
    assert [h.document_id for h in hits] == ["doc_fin"]
    assert memory_store.search(vector, AccessScope.for_documents("u", set()), query_text="4400") == []


def test_hybrid_score_is_semantic_similarity(memory_store, fake_embedder):
    index_document([_chunk("doc_hr", 0, "annual leave days")], fake_embedder, memory_store)
    scope = AccessScope.for_documents("u", {"doc_hr"})
    vector = fake_embedder.embed_query("annual leave days")
    plain = memory_store.search(vector, scope)
    hybrid = memory_store.search(vector, scope, query_text="annual leave days")
    assert hybrid[0].score == pytest.approx(plain[0].score, abs=1e-4)


def test_old_collection_layout_is_detected():
    client = make_client(":memory:")
    client.create_collection("old", vectors_config=models.VectorParams(size=4, distance=models.Distance.COSINE))
    with pytest.raises(RuntimeError, match="older layout"):
        VectorStore(client, "old", 4).ensure_collection()


# ---------- reranking and multi-query ----------

def test_round_robin_takes_best_of_each_list_without_duplicates():
    def hit(cid):
        return SearchHit(cid, 0.5, "t", "d", "d", None, None, "HR")
    lists = [[hit("a1"), hit("a2"), hit("shared")], [hit("shared"), hit("b2")]]
    assert [h.chunk_id for h in _round_robin(lists, 4)] == ["a1", "shared", "a2", "b2"]


def test_reranker_reorders_but_does_not_decide_refusal(memory_store, fake_embedder):
    index_document([_chunk("doc_hr", 0, "leave rules overview"), _chunk("doc_hr", 1, "leave carryover rules")],
                   fake_embedder, memory_store)
    nodes = RagNodes(fake_embedder, memory_store, llm=None, reranker=WordReranker(), min_score=0.1)
    state = {"question": "rules for carryover", "scope": AccessScope.for_documents("u", {"doc_hr"}), "steps": []}
    for step in (nodes.validate, nodes.analyze, nodes.retrieve, nodes.rerank):
        state.update(step(state))
    assert state["hits"][0].text == "leave carryover rules"
    assert state["hits"][0].rerank_score == 0.9
    assert state["best_score"] == max(h.score for h in state["hits"])  # similarity, not rerank score


def test_query_rewriting_retrieves_evidence_for_each_topic(memory_store, fake_embedder):
    index_document([_chunk("doc_hr", 0, "sick leave: 10 paid sick days per year")], fake_embedder, memory_store)
    index_document([_chunk("doc_fin", 0, "hotel costs reimbursed up to 150 dollars per night", "Finance")],
                   fake_embedder, memory_store)
    answer = {"status": "answered", "answer": "Hotels up to 150 dollars; 10 sick days.",
              "citations": [{"source_id": "S1", "quote": "10 paid sick days per year"},
                            {"source_id": "S2", "quote": "up to 150 dollars per night"}]}
    llm = SequenceLLM({"queries": ["sick days", "hotel limit per night"]}, answer)
    nodes = RagNodes(fake_embedder, memory_store, llm, top_k=2, min_score=0.0, query_rewriting=True)
    state = build_graph(nodes).invoke({
        "question": "What is the hotel limit and how many sick days do I get?",
        "scope": AccessScope.for_documents("u", {"doc_hr", "doc_fin"}),
        "steps": [],
    })
    assert state["queries"][1:] == ["sick days", "hotel limit per night"]
    assert {h.document_id for h in state["hits"]} == {"doc_hr", "doc_fin"}
    assert {c.document_id for c in state["result"].citations} == {"doc_hr", "doc_fin"}


def test_rewriting_failure_falls_back_to_the_question(memory_store, fake_embedder):
    class BrokenRewrite:
        def generate_json(self, system, user):
            from app.llm.client import LLMError
            raise LLMError("down")

    nodes = RagNodes(fake_embedder, memory_store, BrokenRewrite(), query_rewriting=True)
    state = {"question": "annual leave", "scope": AccessScope.for_documents("u", {"x"}), "steps": []}
    assert nodes.analyze(state)["queries"] == ["annual leave"]


def test_rewrite_output_is_sanitised(memory_store, fake_embedder):
    llm = SequenceLLM({"queries": ["ok", 5, "", "x" * 500, "a", "b"]})
    nodes = RagNodes(fake_embedder, memory_store, llm, query_rewriting=True)
    queries = nodes.analyze({"question": "q?", "steps": []})["queries"]
    assert queries[0] == "q?" and len(queries) <= 4 and all(len(q) <= 200 for q in queries)
