"""Phase 10 permission tests over the real sample documents.

Every user type asks every evaluation question through the chat API. The fake model below tries to
leak: it quotes every passage it is given and reports conflicts between all of them. The expected
access is written out here from metadata.json, independently of app/security/access.py, and every
document that appears in a prompt, a source, a citation or a conflict is checked against it.
"""

import json
import re

import pytest
from fastapi.testclient import TestClient

from app.config import get_settings
from app.database.models import Department
from app.dependencies import get_llm
from app.evaluation.retrieval_eval import load_questions
from app.ingestion.pipeline import ingest_file
from app.ingestion.seed_samples import DOCUMENTS, document_id_for, sample_files
from app.main import app
from app.rag.prompts import EVIDENCE_PROMPT, REWRITE_PROMPT, VERIFY_PROMPT
from app.retrieval.indexing import index_document

from tests.conftest import auth, make_user, register_document

client = TestClient(app)
METADATA = json.loads((DOCUMENTS / "metadata.json").read_text())
SOURCE = re.compile(r'<source id="(\w+)" document="([^"]*)"[^>]*>\n(.*?)\n</source>', re.S)


def expected_documents(role: str, department: str | None) -> set[str]:
    """The access rules, restated: admins read everything; employees read company-wide documents
    and the department-only documents of their own department; restricted needs an explicit grant."""
    readable = set()
    for name, info in METADATA.items():
        if role == "admin" or info["visibility"] == "company" or (
            info["visibility"] == "department" and info["department"] == department
        ):
            readable.add(name)
    return readable


class LeakyLLM:
    def __init__(self):
        self.prompts: list[str] = []

    def generate_json(self, system, user):
        self.prompts.append(user)
        if system == REWRITE_PROMPT:
            return {"queries": []}
        if system == EVIDENCE_PROMPT:
            return {"sufficient": True}
        if system == VERIFY_PROMPT:
            return {"results": [{"claim": i, "supported": True} for i in range(1, user.count("\nClaim ") + 1)]}
        sources = SOURCE.findall(user)
        return {
            "status": "answered",
            "claims": [{"text": f"{doc} says: {text[:40]}", "citations": [{"source_id": sid, "quote": text[:40]}]}
                       for sid, doc, text in sources],
            "conflicts": [{"description": "everything disagrees", "source_ids": [sid for sid, _, _ in sources]}],
        }


@pytest.fixture
def company(db, memory_store, fake_embedder, monkeypatch):
    monkeypatch.setattr(get_settings(), "min_retrieval_score", -1.0)  # always reach the model
    departments = {}
    for name in sorted({info["department"] for info in METADATA.values()}):
        departments[name] = Department(name=name)
        db.add(departments[name])
    db.commit()
    for path in sample_files():
        info = METADATA[path.name]
        doc_id = document_id_for(path.name)
        register_document(db, doc_id, departments[info["department"]], visibility=info["visibility"],
                          filename=path.name, status=info["status"])
        chunks = ingest_file(path, document=path.name, document_id=doc_id, department=info["department"],
                             effective_date=info["effective_date"], status=info["status"])
        index_document(chunks, fake_embedder, memory_store)
    users = {
        "admin": (make_user(db, "boss@acme.example", role="admin"), "admin", None),
        "no department": (make_user(db, "new@acme.example"), "employee", None),
    }
    for name, department in departments.items():
        users[name] = (make_user(db, f"{name.lower()}@acme.example", department=department), "employee", name)
    return departments, users


def test_every_user_type_sees_exactly_its_documents(company):
    _, users = company
    for label, (user, role, department) in users.items():
        listed = {d["filename"] for d in client.get("/documents", headers=auth(user)).json()}
        assert listed == expected_documents(role, department), label
        for name in set(METADATA) - listed:
            response = client.get(f"/documents/{document_id_for(name)}/file", headers=auth(user))
            assert response.status_code == 404, (label, name)


def test_no_answer_ever_uses_a_document_the_user_may_not_read(company):
    _, users = company
    questions = [q["question"] for q in load_questions()]
    texts = {path.name: path for path in sample_files()}
    for label, (user, role, department) in users.items():
        allowed = expected_documents(role, department)
        llm = LeakyLLM()
        app.dependency_overrides[get_llm] = _provide(llm)
        for question in questions:
            response = client.post("/chat/ask", json={"question": question}, headers=auth(user))
            assert response.status_code == 200, (label, question, response.text)
            answer = response.json()["answer"]
            used = {s["document"] for s in answer["sources"]}
            used |= {c["document"] for c in answer["citations"]}
            used |= {s["document"] for conflict in answer["conflicts"] for s in conflict["sources"]}
            assert used <= allowed, (label, question, used - allowed)
        prompted = {doc for prompt in llm.prompts for _, doc, _ in SOURCE.findall(prompt)}
        assert prompted <= allowed, (label, prompted - allowed)
        if role == "admin":
            assert prompted == set(texts)  # the test really exercises every document
    app.dependency_overrides.pop(get_llm, None)


def _provide(llm):
    # A closure, not `lambda llm=llm: llm`: FastAPI would read that parameter as a request field.
    return lambda: llm


def _search_documents(user, question):
    app.dependency_overrides[get_llm] = lambda: LeakyLLM()
    answer = client.post("/chat/ask", json={"question": question}, headers=auth(user)).json()["answer"]
    app.dependency_overrides.pop(get_llm, None)
    return {s["document"] for s in answer["sources"]}


def test_moving_a_user_to_another_department_changes_access_at_once(company):
    departments, users = company
    hr_user = users["HR"][0]
    admin = users["admin"][0]
    assert "HR_Policy_2026.txt" in _search_documents(hr_user, "How many annual leave days?")
    response = client.patch(f"/users/{hr_user.id}", json={"department_id": departments["Finance"].id},
                            headers=auth(admin))
    assert response.status_code == 200
    found = _search_documents(hr_user, "How many annual leave days?")
    assert not found & {"HR_Policy_2026.txt", "HR_Policy_2024.txt", "Remote_Work_Guidelines_2026.txt"}


def test_restricting_a_document_hides_it_until_a_grant_and_revoking_hides_it_again(company):
    _, users = company
    it_user, admin = users["IT"][0], users["admin"][0]
    doc_id, question = document_id_for("Data_Protection_Policy_2026.txt"), "How quickly must a data breach be reported?"
    assert "Data_Protection_Policy_2026.txt" in _search_documents(it_user, question)

    assert client.patch(f"/documents/{doc_id}", json={"visibility": "restricted"},
                        headers=auth(admin)).status_code == 200
    assert "Data_Protection_Policy_2026.txt" not in _search_documents(it_user, question)
    assert client.get(f"/documents/{doc_id}", headers=auth(it_user)).status_code == 404

    url = f"/documents/{doc_id}/access"
    assert client.put(url, json={"user_ids": [it_user.id]}, headers=auth(admin)).status_code == 200
    assert "Data_Protection_Policy_2026.txt" in _search_documents(it_user, question)
    assert "Data_Protection_Policy_2026.txt" not in _search_documents(users["Legal"][0], question)

    assert client.put(url, json={"user_ids": []}, headers=auth(admin)).status_code == 200
    assert "Data_Protection_Policy_2026.txt" not in _search_documents(it_user, question)


def test_deactivated_user_is_cut_off_immediately(company):
    _, users = company
    user, admin = users["Finance"][0], users["admin"][0]
    headers = auth(user)  # a token issued before deactivation
    assert client.get("/documents", headers=headers).status_code == 200
    assert client.patch(f"/users/{user.id}", json={"is_active": False}, headers=auth(admin)).status_code == 200
    assert client.get("/documents", headers=headers).status_code == 401
    assert client.post("/chat/ask", json={"question": "Hotel limit?"}, headers=headers).status_code == 401
