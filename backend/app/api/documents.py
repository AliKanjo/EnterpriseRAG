"""Document routes. Authentication and admin-only access are added in Phase 8."""

import uuid
from pathlib import Path

from fastapi import APIRouter, Form, HTTPException, UploadFile

from app.config import get_settings
from app.ingestion.models import IngestionError
from app.ingestion.pipeline import ingest_file
from app.ingestion.validation import safe_filename, validate_content, validate_extension

router = APIRouter(prefix="/documents", tags=["documents"])

UPLOAD_DIR = Path(__file__).resolve().parents[3] / "uploads"


@router.post("/upload")
async def upload_document(file: UploadFile, department: str = Form(...)) -> dict:
    settings = get_settings()
    department = department.strip()
    if not department or len(department) > 50:
        raise HTTPException(status_code=422, detail="Department is required (max 50 characters).")

    display_name = safe_filename(file.filename or "document")
    try:
        extension = validate_extension(display_name)
    except IngestionError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc

    # The stored name never contains user input, so it cannot escape the folder.
    document_id = f"doc_{uuid.uuid4().hex[:12]}"
    UPLOAD_DIR.mkdir(exist_ok=True)
    stored = UPLOAD_DIR / f"{document_id}{extension}"

    limit = settings.max_upload_mb * 1024 * 1024
    size = 0
    try:
        with stored.open("wb") as out:
            while block := await file.read(1024 * 1024):
                size += len(block)
                if size > limit:
                    raise HTTPException(
                        status_code=413, detail=f"File is larger than {settings.max_upload_mb} MB."
                    )
                out.write(block)
        validate_content(stored, extension)
        chunks = ingest_file(stored, document=display_name, document_id=document_id, department=department)
    except IngestionError as exc:
        stored.unlink(missing_ok=True)
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc
    except HTTPException:
        stored.unlink(missing_ok=True)
        raise

    return {
        "document_id": document_id,
        "document": display_name,
        "department": department,
        "chunk_count": len(chunks),
        "preview": [chunk.to_dict() for chunk in chunks[:3]],
    }
