"""Checks applied to uploaded files before they are processed."""

import re
import zipfile
from pathlib import Path

from app.ingestion.loaders import SUPPORTED_EXTENSIONS
from app.ingestion.models import IngestionError


def safe_filename(name: str) -> str:
    """Keep only the base name and replace unusual characters."""
    base = Path(name.replace("\\", "/")).name
    base = re.sub(r"[^A-Za-z0-9._ -]", "_", base).strip(" .")
    return base or "document"


def validate_extension(filename: str) -> str:
    extension = Path(filename).suffix.lower()
    if extension not in SUPPORTED_EXTENSIONS:
        raise IngestionError("Unsupported file type. Allowed: PDF, DOCX, TXT.", 415)
    return extension


def validate_content(path: Path, extension: str) -> None:
    """Check that the file's bytes really match its extension."""
    head = path.read_bytes()[:8]
    if extension == ".pdf" and not head.startswith(b"%PDF-"):
        raise IngestionError("The file is not a valid PDF.", 415)
    if extension == ".docx":
        if not head.startswith(b"PK\x03\x04") or not zipfile.is_zipfile(path):
            raise IngestionError("The file is not a valid DOCX.", 415)
    if extension == ".txt" and b"\x00" in path.read_bytes()[:4096]:
        raise IngestionError("The file does not look like a text file.", 415)
