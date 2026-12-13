"""Document routes. Reading follows the document permissions; changing needs an administrator."""

import re
import uuid

from fastapi import APIRouter, BackgroundTasks, Depends, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.schemas import AccessGrants, DocumentOut, DocumentStatus, DocumentUpdate, Visibility
from app.config import get_settings
from app.database.audit import audit
from app.database.models import Department, Document, DocumentAccess, User
from app.database.session import get_db, get_session_factory
from app.dependencies import get_current_user, get_embedder, get_vector_store, require_admin
from app.ingestion.embeddings import Embedder
from app.ingestion.models import IngestionError
from app.ingestion.service import parse_date, process_document, stored_path, upload_dir
from app.ingestion.validation import safe_filename, validate_content, validate_extension
from app.retrieval.vector_store import VectorStore
from app.security.access import can_read_document, readable_documents_query

router = APIRouter(prefix="/documents", tags=["documents"])

_DOCUMENT_ID = re.compile(r"^doc_[0-9a-f]{12}$")
_MEDIA_TYPES = {
    ".pdf": "application/pdf",
    ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    ".txt": "text/plain; charset=utf-8",
}


def _date_or_422(value: str | None) -> str | None:
    try:
        return parse_date(value)
    except ValueError:
        raise HTTPException(status_code=422, detail="effective_date must be YYYY-MM-DD.") from None


def _department_or_422(db: Session, department_id: int) -> Department:
    department = db.get(Department, department_id)
    if department is None:
        raise HTTPException(status_code=422, detail="Unknown department.")
    return department


def _document_or_404(db: Session, document_id: str) -> Document:
    document = db.get(Document, document_id) if _DOCUMENT_ID.match(document_id) else None
    if document is None:
        raise HTTPException(status_code=404, detail="Document not found.")
    return document


def _readable_or_404(db: Session, user: User, document_id: str) -> Document:
    """404 (not 403) for documents the user may not read, so their existence is not revealed."""
    document = _document_or_404(db, document_id)
    if not can_read_document(db, user, document.id):
        raise HTTPException(status_code=404, detail="Document not found.")
    return document


@router.post("", response_model=DocumentOut, status_code=202)
async def upload_document(
    background: BackgroundTasks,
    file: UploadFile,
    department_id: int = Form(...),
    visibility: Visibility = Form(default="department"),
    effective_date: str | None = Form(default=None),
    status: DocumentStatus = Form(default="active"),
    db: Session = Depends(get_db),
    admin: User = Depends(require_admin),
    embedder: Embedder = Depends(get_embedder),
    store: VectorStore = Depends(get_vector_store),
) -> Document:
    """Store and register the file now; extract and index it in the background.

    Poll GET /documents/{id} until processing_status is "indexed" or "failed".
    """
    _department_or_422(db, department_id)
    effective_date = _date_or_422(effective_date)
    filename = safe_filename(file.filename or "document")
    try:
        extension = validate_extension(filename)
    except IngestionError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc

    document = Document(
        id=f"doc_{uuid.uuid4().hex[:12]}", filename=filename, extension=extension, department_id=department_id,
        visibility=visibility, effective_date=effective_date, status=status, uploaded_by=admin.id,
    )
    path = stored_path(document)
    limit = get_settings().max_upload_mb * 1024 * 1024
    size = 0
    try:
        with path.open("wb") as out:
            while block := await file.read(1024 * 1024):
                size += len(block)
                if size > limit:
                    raise HTTPException(status_code=413, detail=f"File is larger than {limit // 1024 // 1024} MB.")
                out.write(block)
        validate_content(path, extension)
    except IngestionError as exc:
        path.unlink(missing_ok=True)
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc
    except BaseException:
        path.unlink(missing_ok=True)
        raise

    document.size_bytes = size
    db.add(document)
    audit(db, "document_uploaded", actor_id=admin.id, target_type="document", target_id=document.id,
          details={"filename": filename, "department_id": department_id, "visibility": visibility})
    db.commit()
    background.add_task(process_document, document.id, get_session_factory(), embedder, store)
    return document


@router.get("", response_model=list[DocumentOut])
def list_documents(db: Session = Depends(get_db), user: User = Depends(get_current_user)) -> list[Document]:
    ids = readable_documents_query(user)
    return list(db.scalars(select(Document).where(Document.id.in_(ids)).order_by(Document.created_at.desc())))


@router.get("/{document_id}", response_model=DocumentOut)
def get_document(document_id: str, db: Session = Depends(get_db), user: User = Depends(get_current_user)) -> Document:
    return _readable_or_404(db, user, document_id)


@router.get("/{document_id}/file")
def download_document(
    document_id: str, db: Session = Depends(get_db), user: User = Depends(get_current_user)
) -> FileResponse:
    """The original file, for opening a cited source. PDFs open in the browser; others download."""
    document = _readable_or_404(db, user, document_id)
    path = stored_path(document)
    if not path.exists():
        raise HTTPException(status_code=404, detail="The stored file is missing.")
    disposition = "inline" if document.extension == ".pdf" else "attachment"
    return FileResponse(
        path, media_type=_MEDIA_TYPES[document.extension], filename=document.filename,
        content_disposition_type=disposition,
    )


@router.patch("/{document_id}", response_model=DocumentOut)
def update_document(
    document_id: str,
    body: DocumentUpdate,
    db: Session = Depends(get_db),
    admin: User = Depends(require_admin),
    store: VectorStore = Depends(get_vector_store),
) -> Document:
    """Change status, effective date, visibility or department. Search data is updated too."""
    document = _document_or_404(db, document_id)
    changes = body.model_dump(exclude_unset=True)
    payload: dict = {}
    if "effective_date" in changes:
        changes["effective_date"] = _date_or_422(changes["effective_date"])
        document.effective_date = changes["effective_date"]
        payload["effective_date"] = document.effective_date
    if changes.get("status"):
        document.status = changes["status"]
        payload["status"] = document.status
    if changes.get("visibility"):
        document.visibility = changes["visibility"]
    if changes.get("department_id") is not None:
        department = _department_or_422(db, changes["department_id"])
        document.department_id = department.id
        payload["department"] = department.name
    if not changes:
        raise HTTPException(status_code=422, detail="Nothing to update.")
    if payload and document.processing_status == "indexed":
        store.set_document_metadata(document.id, **payload)
    audit(db, "document_updated", actor_id=admin.id, target_type="document", target_id=document.id, details=changes)
    db.commit()
    return document


@router.put("/{document_id}/access", response_model=AccessGrants)
def set_document_access(
    document_id: str, body: AccessGrants, db: Session = Depends(get_db), admin: User = Depends(require_admin)
) -> AccessGrants:
    """Replace the explicit grants (extra users and departments that may read the document)."""
    document = _document_or_404(db, document_id)
    user_ids, department_ids = sorted(set(body.user_ids)), sorted(set(body.department_ids))
    if user_ids and len(db.scalars(select(User.id).where(User.id.in_(user_ids))).all()) != len(user_ids):
        raise HTTPException(status_code=422, detail="Unknown user in user_ids.")
    if department_ids and len(
        db.scalars(select(Department.id).where(Department.id.in_(department_ids))).all()
    ) != len(department_ids):
        raise HTTPException(status_code=422, detail="Unknown department in department_ids.")
    document.grants = [DocumentAccess(user_id=u) for u in user_ids] + [
        DocumentAccess(department_id=d) for d in department_ids
    ]
    audit(db, "document_access_changed", actor_id=admin.id, target_type="document", target_id=document.id,
          details={"user_ids": user_ids, "department_ids": department_ids})
    db.commit()
    return AccessGrants(user_ids=user_ids, department_ids=department_ids)


@router.get("/{document_id}/access", response_model=AccessGrants)
def get_document_access(document_id: str, db: Session = Depends(get_db), _: User = Depends(require_admin)) -> AccessGrants:
    document = _document_or_404(db, document_id)
    return AccessGrants(
        user_ids=[g.user_id for g in document.grants if g.user_id is not None],
        department_ids=[g.department_id for g in document.grants if g.department_id is not None],
    )


@router.post("/{document_id}/reindex", response_model=DocumentOut, status_code=202)
def reindex_document(
    document_id: str,
    background: BackgroundTasks,
    db: Session = Depends(get_db),
    admin: User = Depends(require_admin),
    embedder: Embedder = Depends(get_embedder),
    store: VectorStore = Depends(get_vector_store),
) -> Document:
    document = _document_or_404(db, document_id)
    document.processing_status = "queued"
    audit(db, "document_reindexed", actor_id=admin.id, target_type="document", target_id=document.id)
    db.commit()
    background.add_task(process_document, document.id, get_session_factory(), embedder, store)
    return document


@router.delete("/{document_id}", status_code=204)
def delete_document(
    document_id: str,
    db: Session = Depends(get_db),
    admin: User = Depends(require_admin),
    store: VectorStore = Depends(get_vector_store),
) -> None:
    """Remove the vectors first, then the file, then the record."""
    document = _document_or_404(db, document_id)
    store.delete_document(document.id)
    stored_path(document).unlink(missing_ok=True)
    audit(db, "document_deleted", actor_id=admin.id, target_type="document", target_id=document.id,
          details={"filename": document.filename})
    db.delete(document)
    db.commit()


__all__ = ["router", "upload_dir"]
