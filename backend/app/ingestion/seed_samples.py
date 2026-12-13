"""Load the sample documents: departments, document records, stored files and vectors.

Run from the backend folder, after `alembic upgrade head`:
    python -m app.ingestion.seed_samples

Uses data/sample_documents/metadata.json for department, visibility, effective date and
status. Document ids are derived from the file name, so running it again replaces the
old copies.
"""

import hashlib
import json
import shutil
from pathlib import Path

from sqlalchemy import select

from app.database.models import Department, Document
from app.database.session import get_session_factory
from app.dependencies import get_embedder, get_vector_store
from app.ingestion.loaders import SUPPORTED_EXTENSIONS
from app.ingestion.service import process_document, stored_path

DOCUMENTS = Path(__file__).resolve().parents[3] / "data" / "sample_documents"


def document_id_for(filename: str) -> str:
    return "doc_" + hashlib.sha256(filename.encode()).hexdigest()[:12]


def sample_files() -> list[Path]:
    return sorted(p for p in DOCUMENTS.iterdir() if p.suffix.lower() in SUPPORTED_EXTENSIONS)


def main() -> None:
    metadata = json.loads((DOCUMENTS / "metadata.json").read_text())
    factory = get_session_factory()
    embedder, store = get_embedder(), get_vector_store()
    with factory() as db:
        for path in sample_files():
            info = metadata.get(path.name, {})
            name = info.get("department", "General")
            department = db.scalar(select(Department).where(Department.name == name))
            if department is None:
                department = Department(name=name)
                db.add(department)
                db.flush()
            document = db.get(Document, document_id_for(path.name)) or Document(id=document_id_for(path.name))
            document.filename, document.extension = path.name, path.suffix.lower()
            document.size_bytes = path.stat().st_size
            document.department_id = department.id
            document.visibility = info.get("visibility", "department")
            document.effective_date = info.get("effective_date")
            document.status = info.get("status", "active")
            document.processing_status = "queued"
            db.merge(document)
            db.commit()
            shutil.copyfile(path, stored_path(document))
    with factory() as db:
        for document in db.scalars(select(Document).where(Document.processing_status == "queued")):
            process_document(document.id, factory, embedder, store)
        db.expire_all()
        for document in db.scalars(select(Document).order_by(Document.filename)):
            print(f"{document.filename}: {document.processing_status}, {document.chunk_count} chunks, "
                  f"{document.visibility}, {document.status}")
    store.client.close()


if __name__ == "__main__":
    main()
