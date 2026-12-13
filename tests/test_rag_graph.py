import math

from app.rag.graph import build_graph
from app.rag.nodes import RagNodes
from app.security.access import AccessScope

from tests.test_rag_pipeline import _index

GOOD = {"status": "answered", "answer": "Full-time employees get 20 working days.",
        "citations": [{"source_id": "S1", "quote": "20 working days of annual leave"}]}
BAD = {"status": "answered", "answer": "You get 30 days.",
       "citations": [{"source_id": "S1", "quote": "you get 30 days off"}]}


class SequenceLLM:
    """Returns the given replies in order and records each prompt."""

    def __init__(self, *replies):
        self.replies = list(replies)
        self.prompts = []

    def generate_json(self, system, user):
        self.prompts.append(user)
        return self.replies.pop(0)


def _run(store, embedder, llm, question="How many annual leave days do full-time employees get?",
         scope_ids=("doc_hr",), min_score=0.1):
    nodes = RagNodes(embedder, store, llm, min_score=min_score)
    state = build_graph(nodes).invoke(
        {"question": question, "scope": AccessScope.for_documents("u", set(scope_ids)), "steps": []}
    )
    return state["result"]


def _cosine(a, b):
    return sum(x * y for x, y in zip(a, b)) / (math.sqrt(sum(x * x for x in a)) * math.sqrt(sum(y * y for y in b)))


def test_happy_path_steps(memory_store, fake_embedder):
    _index(memory_store, fake_embedder)
    result = _run(memory_store, fake_embedder, SequenceLLM(GOOD))
    assert result.status == "answered"
    assert result.steps == ["validate", "analyze", "retrieve", "rerank", "generate", "check_citations", "respond"]


def test_empty_scope_stops_at_validate(memory_store, fake_embedder):
    _index(memory_store, fake_embedder)
    llm = SequenceLLM()
    result = _run(memory_store, fake_embedder, llm, scope_ids=())
    assert result.steps == ["validate", "abstain"]
    assert "access" in result.explanation
    assert llm.prompts == []


def test_weak_evidence_retries_once_then_abstains(memory_store, fake_embedder):
    _index(memory_store, fake_embedder)
    llm = SequenceLLM()
    result = _run(memory_store, fake_embedder, llm, question="company revenue figures", min_score=0.99)
    assert result.status == "insufficient_evidence"
    assert result.steps == ["validate", "analyze", "retrieve", "rerank", "rewrite_query",
                            "retrieve", "rerank", "abstain"]
    assert llm.prompts == []


def test_retry_with_keyword_query_can_recover(memory_store, fake_embedder):
    _index(memory_store, fake_embedder, text="annual leave entitlement: 20 working days of annual leave")
    question = "Can you please tell me what is my annual leave?"
    document = fake_embedder.embed_documents(["annual leave entitlement: 20 working days of annual leave"])[0]
    first = _cosine(fake_embedder.embed_query(question), document)
    second = _cosine(fake_embedder.embed_query("annual leave"), document)
    assert second > first
    result = _run(memory_store, fake_embedder, SequenceLLM(GOOD), question=question, min_score=(first + second) / 2)
    assert result.status == "answered"
    assert "rewrite_query" in result.steps


def test_unverified_citation_is_regenerated_with_feedback(memory_store, fake_embedder):
    _index(memory_store, fake_embedder)
    llm = SequenceLLM(BAD, GOOD)
    result = _run(memory_store, fake_embedder, llm)
    assert result.status == "answered"
    assert result.steps.count("generate") == 2
    assert "Note:" not in llm.prompts[0] and "Note:" in llm.prompts[1]


def test_unverified_citation_twice_abstains(memory_store, fake_embedder):
    _index(memory_store, fake_embedder)
    llm = SequenceLLM(BAD, BAD)
    result = _run(memory_store, fake_embedder, llm)
    assert result.status == "insufficient_evidence"
    assert result.steps.count("generate") == 2
    assert result.steps[-1] == "abstain"


def test_llm_insufficient_is_not_retried(memory_store, fake_embedder):
    _index(memory_store, fake_embedder)
    llm = SequenceLLM({"status": "insufficient_evidence", "explanation": "Not covered."})
    result = _run(memory_store, fake_embedder, llm)
    assert result.steps.count("generate") == 1
    assert "Not covered." in result.explanation
