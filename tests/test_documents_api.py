from fastapi.testclient import TestClient
from sqlalchemy import select

from app.database.models import AuditLog, Document
from app.main import app
from app.security.access import AccessScope

from tests.conftest import auth

client = TestClient(app)
LEAVE = b"4.2 Annual Leave\nFull-time employees receive 20 working days of leave per year."


def _upload(user, department, name="HR_Policy.txt", data=LEAVE, **fields):
    form = {"department_id": str(department.id), **fields}
    return client.post("/documents", files={"file": (name, data, "text/plain")}, data=form, headers=auth(user))


def test_upload_is_processed_and_indexed(db, admin, departments, memory_store):
    response = _upload(admin, departments["HR"], effective_date="2026-01-01")
    assert response.status_code == 202
    document_id = response.json()["id"]
    detail = client.get(f"/documents/{document_id}", headers=auth(admin)).json()
    assert detail["processing_status"] == "indexed" and detail["chunk_count"] == 1
    hits = memory_store.search([0.1] * 64, AccessScope.for_documents("x", {document_id}))
    assert hits[0].department == "HR" and hits[0].effective_date == "2026-01-01"
    assert db.scalar(select(AuditLog).where(AuditLog.action == "document_uploaded")).actor_id == admin.id


def test_only_admins_upload_change_or_delete(hr_user, departments, admin):
    assert _upload(hr_user, departments["HR"]).status_code == 403
    document_id = _upload(admin, departments["HR"]).json()["id"]
    assert client.patch(f"/documents/{document_id}", json={"status": "superseded"},
                        headers=auth(hr_user)).status_code == 403
    assert client.delete(f"/documents/{document_id}", headers=auth(hr_user)).status_code == 403
    assert client.post("/documents", files={"file": ("a.txt", LEAVE, "text/plain")},
                       data={"department_id": "1"}).status_code == 401


def test_upload_validation(admin, departments, tmp_path):
    assert _upload(admin, departments["HR"], name="x.exe", data=b"MZ").status_code == 415
    assert _upload(admin, departments["HR"], name="x.pdf", data=b"not a pdf").status_code == 415
    assert _upload(admin, departments["HR"], effective_date="13/12/2026").status_code == 422
    assert client.post("/documents", files={"file": ("a.txt", LEAVE, "text/plain")},
                       data={"department_id": "999"}, headers=auth(admin)).status_code == 422
    uploads = tmp_path / "uploads"
    assert not uploads.exists() or list(uploads.iterdir()) == []  # nothing left behind


def test_oversized_upload(admin, departments, monkeypatch):
    from app.config import get_settings

    monkeypatch.setattr(get_settings(), "max_upload_mb", 1)
    assert _upload(admin, departments["HR"], data=b"a" * (1024 * 1024 + 1)).status_code == 413


def test_unreadable_file_is_marked_failed(admin, departments):
    response = _upload(admin, departments["HR"], name="blank.txt", data=b"   \n  ")
    detail = client.get(f"/documents/{response.json()['id']}", headers=auth(admin)).json()
    assert detail["processing_status"] == "failed" and "No extractable text" in detail["processing_error"]


def test_update_metadata_updates_search_payload(admin, departments, memory_store):
    document_id = _upload(admin, departments["HR"]).json()["id"]
    response = client.patch(f"/documents/{document_id}", headers=auth(admin),
                            json={"status": "superseded", "effective_date": "2024-01-01",
                                  "department_id": departments["Finance"].id})
    assert response.status_code == 200
    hit = memory_store.search([0.1] * 64, AccessScope.for_documents("x", {document_id}))[0]
    assert (hit.status, hit.effective_date, hit.department) == ("superseded", "2024-01-01", "Finance")
    assert client.patch(f"/documents/{document_id}", json={}, headers=auth(admin)).status_code == 422


def test_delete_removes_record_vectors_and_file(db, admin, departments, memory_store, tmp_path):
    document_id = _upload(admin, departments["HR"]).json()["id"]
    assert client.delete(f"/documents/{document_id}", headers=auth(admin)).status_code == 204
    assert memory_store.count_document(document_id) == 0
    assert db.get(Document, document_id) is None
    assert list((tmp_path / "uploads").iterdir()) == []
    assert client.delete(f"/documents/{document_id}", headers=auth(admin)).status_code == 404


def test_reindex(admin, departments):
    document_id = _upload(admin, departments["HR"]).json()["id"]
    response = client.post(f"/documents/{document_id}/reindex", headers=auth(admin))
    assert response.status_code == 202
    assert client.get(f"/documents/{document_id}", headers=auth(admin)).json()["processing_status"] == "indexed"


def test_access_grants_validation(admin, departments, hr_user):
    document_id = _upload(admin, departments["Finance"], visibility="restricted").json()["id"]
    url = f"/documents/{document_id}/access"
    assert client.put(url, json={"user_ids": [9999]}, headers=auth(admin)).status_code == 422
    assert client.put(url, json={"user_ids": [hr_user.id]}, headers=auth(hr_user)).status_code == 403
    assert client.put(url, json={"user_ids": [hr_user.id, hr_user.id]}, headers=auth(admin)).json() == {
        "user_ids": [hr_user.id], "department_ids": []}
    assert client.get(url, headers=auth(admin)).json()["user_ids"] == [hr_user.id]


def test_invalid_document_ids(admin):
    for bad in ("../../etc/passwd", "doc_ZZZZ", "doc_0000000000000"):
        assert client.get(f"/documents/{bad}", headers=auth(admin)).status_code == 404
