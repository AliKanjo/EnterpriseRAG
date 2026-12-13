"""Document-level permissions, end to end. These are the security tests the blueprint asks for."""

import pytest
from fastapi.testclient import TestClient

from app.config import get_settings
from app.database.models import Document, DocumentAccess
from app.dependencies import get_llm
from app.ingestion.models import Chunk, ChunkMetadata
from app.main import app
from app.retrieval.indexing import index_document
from app.security.access import scope_for_user

from tests.conftest import auth, make_user, register_document
from tests.test_reliability import RoutingLLM

client = TestClient(app)

HR_DOC, FIN_DOC, COMPANY_DOC, SECRET_DOC = "doc_00000000000a", "doc_00000000000b", "doc_00000000000c", "doc_00000000000d"
HR_TEXT = "Annual leave: full-time employees get 20 working days of annual leave."
FIN_TEXT = "Annual leave payout: unused annual leave days are paid at the daily salary rate."
COMPANY_TEXT = "Annual leave requests are submitted in the company portal."
SECRET_TEXT = "Annual leave for executives: 35 days of annual leave."


def _index(store, embedder, document_id, text, department):
    chunk = Chunk(chunk_id=f"{document_id}_c0000", text=text,
                  metadata=ChunkMetadata(document=f"{document_id}.txt", document_id=document_id, page=None,
                                         department=department, section="Leave", chunk_index=0))
    index_document([chunk], embedder, store)


@pytest.fixture
def library(db, departments, memory_store, fake_embedder):
    """Four documents with different visibility, in the database and in the vector store."""
    register_document(db, HR_DOC, departments["HR"])
    register_document(db, FIN_DOC, departments["Finance"])
    register_document(db, COMPANY_DOC, departments["IT"], visibility="company")
    register_document(db, SECRET_DOC, departments["HR"], visibility="restricted")
    for doc, text, dept in ((HR_DOC, HR_TEXT, "HR"), (FIN_DOC, FIN_TEXT, "Finance"),
                            (COMPANY_DOC, COMPANY_TEXT, "IT"), (SECRET_DOC, SECRET_TEXT, "HR")):
        _index(memory_store, fake_embedder, doc, text, dept)


# ---------- permission rules ----------

def test_scope_rules(db, library, admin, hr_user, finance_user, departments):
    assert scope_for_user(db, hr_user).allowed_document_ids == {HR_DOC, COMPANY_DOC}
    assert scope_for_user(db, finance_user).allowed_document_ids == {FIN_DOC, COMPANY_DOC}
    assert scope_for_user(db, admin).allowed_document_ids == {HR_DOC, FIN_DOC, COMPANY_DOC, SECRET_DOC}


def test_explicit_grants(db, library, hr_user, finance_user, departments):
    db.add(DocumentAccess(document_id=SECRET_DOC, user_id=hr_user.id))
    db.add(DocumentAccess(document_id=HR_DOC, department_id=departments["Finance"].id))
    db.commit()
    assert SECRET_DOC in scope_for_user(db, hr_user).allowed_document_ids
    assert SECRET_DOC not in scope_for_user(db, finance_user).allowed_document_ids
    assert HR_DOC in scope_for_user(db, finance_user).allowed_document_ids


def test_user_without_department_sees_only_company_documents(db, library, hr_user):
    # Regression guard: a user grant row has department_id NULL; a user without a department
    # must not match it through a "department_id IS NULL" comparison.
    db.add(DocumentAccess(document_id=SECRET_DOC, user_id=hr_user.id))
    db.commit()
    loner = make_user(db, "loner@acme.example")
    assert scope_for_user(db, loner).allowed_document_ids == {COMPANY_DOC}


# ---------- end to end through the API ----------

def _ask(user, question="How many annual leave days?", llm=None, **extra):
    llm = llm or RoutingLLM(evidence={"sufficient": False, "missing": "test"})
    app.dependency_overrides[get_llm] = lambda: llm
    response = client.post("/chat/ask", json={"question": question, **extra}, headers=auth(user))
    return response, llm


@pytest.fixture
def open_gate(monkeypatch):
    monkeypatch.setattr(get_settings(), "min_retrieval_score", 0.0)


def test_other_departments_text_never_reaches_the_llm(library, hr_user, open_gate):
    response, llm = _ask(hr_user)
    assert response.status_code == 200
    prompts = " ".join(user for _, user in llm.calls)
    assert "20 working days" in prompts  # own department
    assert "paid at the daily salary rate" not in prompts  # Finance
    assert "35 days" not in prompts  # restricted
    sources = {s["chunk_id"].split("_c")[0] for s in response.json()["answer"]["sources"]}
    assert sources <= {HR_DOC, COMPANY_DOC}


def test_department_filter_cannot_widen_access(library, hr_user, open_gate):
    response, llm = _ask(hr_user, department="Finance")
    assert response.json()["answer"]["status"] == "insufficient_evidence"
    assert response.json()["answer"]["sources"] == []
    assert "salary rate" not in " ".join(u for _, u in llm.calls)


def test_user_with_no_documents_is_refused_without_search(db, library, open_gate):
    loner = make_user(db, "loner@acme.example")
    db.query(Document).filter(Document.visibility == "company").delete()
    db.commit()
    response, llm = _ask(loner)
    assert response.json()["answer"]["steps"] == ["validate", "abstain"]
    assert llm.calls == []


def test_documents_list_detail_and_file_follow_permissions(library, hr_user, tmp_path):
    listed = {d["id"] for d in client.get("/documents", headers=auth(hr_user)).json()}
    assert listed == {HR_DOC, COMPANY_DOC}
    assert client.get(f"/documents/{FIN_DOC}", headers=auth(hr_user)).status_code == 404  # hidden, not 403
    assert client.get(f"/documents/{FIN_DOC}/file", headers=auth(hr_user)).status_code == 404
    uploads = tmp_path / "uploads"
    uploads.mkdir(exist_ok=True)
    (uploads / f"{HR_DOC}.txt").write_text(HR_TEXT)
    response = client.get(f"/documents/{HR_DOC}/file", headers=auth(hr_user))
    assert response.status_code == 200 and response.text == HR_TEXT
    assert response.headers["content-disposition"].startswith("attachment")


def test_unauthenticated_chat_is_rejected(library):
    assert client.post("/chat/ask", json={"question": "annual leave"}).status_code == 401


# ---------- conversations and feedback ----------

def _answered_llm():
    return RoutingLLM(answers=[{"status": "answered", "claims": [
        {"text": "Full-time employees get 20 days.",
         "citations": [{"source_id": "S1", "quote": "20 working days of annual leave"}]}]}])


def test_conversation_history_is_private(library, hr_user, finance_user, open_gate, monkeypatch):
    monkeypatch.setattr(get_settings(), "retrieval_top_k", 1)
    response, _ = _ask(hr_user, llm=_answered_llm())
    body = response.json()
    assert body["answer"]["status"] == "answered"
    conversation_id = body["conversation_id"]

    follow_up, _ = _ask(hr_user, question="And part-time?", conversation_id=conversation_id)
    assert follow_up.json()["conversation_id"] == conversation_id

    history = client.get(f"/chat/conversations/{conversation_id}", headers=auth(hr_user)).json()
    assert [m["role"] for m in history["messages"]] == ["user", "assistant", "user", "assistant"]
    assert history["messages"][1]["answer"]["claims"][0]["text"] == "Full-time employees get 20 days."
    assert [c["id"] for c in client.get("/chat/conversations", headers=auth(hr_user)).json()] == [conversation_id]

    assert client.get(f"/chat/conversations/{conversation_id}", headers=auth(finance_user)).status_code == 404
    assert client.get("/chat/conversations", headers=auth(finance_user)).json() == []
    other, _ = _ask(finance_user, conversation_id=conversation_id)
    assert other.status_code == 404
    assert client.delete(f"/chat/conversations/{conversation_id}", headers=auth(finance_user)).status_code == 404
    assert client.delete(f"/chat/conversations/{conversation_id}", headers=auth(hr_user)).status_code == 204


def test_feedback(library, hr_user, finance_user, admin, open_gate):
    response, _ = _ask(hr_user)
    message_id = response.json()["message_id"]
    url = f"/chat/messages/{message_id}/feedback"
    assert client.post(url, json={"rating": 1}, headers=auth(finance_user)).status_code == 404
    assert client.post(url, json={"rating": 5}, headers=auth(hr_user)).status_code == 422
    assert client.post(url, json={"rating": 1}, headers=auth(hr_user)).status_code == 204
    assert client.post(url, json={"rating": -1, "comment": "Wrong"}, headers=auth(hr_user)).status_code == 204
    stats = client.get("/admin/stats", headers=auth(admin)).json()
    assert stats["feedback"] == {"positive": 0, "negative": 1}
    assert stats["questions"] == {"total": 1, "refused": 1, "answered": 0}
    assert client.post(f"/chat/messages/{message_id - 1}/feedback", json={"rating": 1},
                       headers=auth(hr_user)).status_code == 404  # a question, not an answer


def test_admin_dashboard_is_admin_only(library, admin, hr_user):
    assert client.get("/admin/stats", headers=auth(hr_user)).status_code == 403
    assert client.get("/admin/audit-logs", headers=auth(hr_user)).status_code == 403
    stats = client.get("/admin/stats", headers=auth(admin)).json()
    assert stats["documents"]["total"] == 4 and stats["documents"]["indexed"] == 4
    client.post("/departments", json={"name": "Legal"}, headers=auth(admin))
    logs = client.get("/admin/audit-logs?action=department_created", headers=auth(admin)).json()
    assert logs[0]["details"] == {"name": "Legal"}
    assert logs[0]["actor_email"] == admin.email
