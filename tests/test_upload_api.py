from fastapi.testclient import TestClient

from app.api import documents
from app.main import app

client = TestClient(app)


def _upload(name, data, department="HR", content_type="text/plain"):
    return client.post(
        "/documents/upload",
        files={"file": (name, data, content_type)},
        data={"department": department},
    )


def test_upload_txt_returns_chunks_with_metadata(tmp_path, monkeypatch):
    monkeypatch.setattr(documents, "UPLOAD_DIR", tmp_path)
    body = b"4.2 Annual Leave\nFull-time employees receive 20 working days of leave per year."
    response = _upload("HR_Policy.txt", body)
    assert response.status_code == 200
    data = response.json()
    assert data["chunk_count"] == 1
    assert data["preview"][0]["metadata"]["section"] == "4.2 Annual Leave"
    assert data["preview"][0]["metadata"]["department"] == "HR"
    assert len(list(tmp_path.iterdir())) == 1


def test_upload_rejects_unsupported_type(tmp_path, monkeypatch):
    monkeypatch.setattr(documents, "UPLOAD_DIR", tmp_path)
    assert _upload("malware.exe", b"MZ").status_code == 415
    assert list(tmp_path.iterdir()) == []


def test_upload_rejects_fake_pdf_and_cleans_up(tmp_path, monkeypatch):
    monkeypatch.setattr(documents, "UPLOAD_DIR", tmp_path)
    assert _upload("x.pdf", b"plain text pretending").status_code == 415
    assert list(tmp_path.iterdir()) == []


def test_upload_rejects_oversized_file(tmp_path, monkeypatch):
    monkeypatch.setattr(documents, "UPLOAD_DIR", tmp_path)
    monkeypatch.setattr(documents.get_settings(), "max_upload_mb", 1)
    assert _upload("big.txt", b"a" * (1024 * 1024 + 1)).status_code == 413
    assert list(tmp_path.iterdir()) == []


def test_upload_requires_department(tmp_path, monkeypatch):
    monkeypatch.setattr(documents, "UPLOAD_DIR", tmp_path)
    assert _upload("a.txt", b"hello world, this is text", department="  ").status_code == 422


def test_upload_indexes_and_delete_removes(tmp_path, monkeypatch, memory_store):
    monkeypatch.setattr(documents, "UPLOAD_DIR", tmp_path)
    body = b"4.2 Annual Leave\nFull-time employees receive 20 working days of leave per year."
    data = _upload("HR_Policy.txt", body).json()
    document_id = data["document_id"]
    assert data["indexed_count"] == 1
    assert memory_store.count_document(document_id) == 1

    response = client.delete(f"/documents/{document_id}")
    assert response.status_code == 200
    assert response.json()["deleted_chunks"] == 1
    assert memory_store.count_document(document_id) == 0
    assert list(tmp_path.iterdir()) == []


def test_delete_unknown_or_invalid_document(tmp_path, monkeypatch):
    monkeypatch.setattr(documents, "UPLOAD_DIR", tmp_path)
    assert client.delete("/documents/doc_000000000000").status_code == 404
    assert client.delete("/documents/..%2Fsecret").status_code in (404, 422)
