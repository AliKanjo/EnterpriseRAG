from fastapi.testclient import TestClient

from app.config import get_settings
from app.dependencies import get_llm
from app.main import app

from tests.test_rag_pipeline import FakeLLM, _index

client = TestClient(app)


def test_ask_returns_cited_answer(memory_store, fake_embedder, monkeypatch):
    _index(memory_store, fake_embedder)
    monkeypatch.setattr(get_settings(), "min_retrieval_score", 0.1)
    for flag in ("query_rewriting", "evidence_check", "claim_verification"):
        monkeypatch.setattr(get_settings(), flag, False)
    app.dependency_overrides[get_llm] = lambda: FakeLLM(
        {"status": "answered", "answer": "20 working days.",
         "citations": [{"source_id": "S1", "quote": "20 working days of annual leave"}]})
    response = client.post("/chat/ask", json={"question": "How many annual leave days do I get?"})
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "answered"
    assert body["citations"][0]["page"] == 12


def test_ask_without_llm_key_is_503(memory_store, fake_embedder, monkeypatch):
    _index(memory_store, fake_embedder)
    monkeypatch.setattr(get_settings(), "groq_api_key", "")
    response = client.post("/chat/ask", json={"question": "How many annual leave days do I get?"})
    assert response.status_code == 503


def test_ask_is_closed_outside_development(monkeypatch):
    monkeypatch.setattr(get_settings(), "environment", "production")
    app.dependency_overrides[get_llm] = lambda: FakeLLM({"status": "insufficient_evidence"})
    assert client.post("/chat/ask", json={"question": "anything at all"}).status_code == 403


def test_ask_validates_question():
    app.dependency_overrides[get_llm] = lambda: FakeLLM({"status": "insufficient_evidence"})
    assert client.post("/chat/ask", json={"question": ""}).status_code == 422
