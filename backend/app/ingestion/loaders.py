"""Extract text from PDF, DOCX and TXT files into segments."""

from pathlib import Path

from docx import Document as DocxDocument
from docx.table import Table
from docx.text.paragraph import Paragraph
from pypdf import PdfReader
from pypdf.errors import PyPdfError

from app.ingestion.cleaning import (
    clean_text,
    heading_of,
    split_sections,
    strip_repeated_lines,
    unwrap_lines,
)
from app.ingestion.models import IngestionError, Segment

SUPPORTED_EXTENSIONS = {".pdf", ".docx", ".txt"}


def _segments_from_text(text: str, page: int | None, current: str | None) -> tuple[list[Segment], str | None]:
    """Turn cleaned text into segments and report the section still active at the end."""
    segments = []
    for section, body in split_sections(text, current):
        body = unwrap_lines(body)
        if body:
            segments.append(Segment(text=body, page=page, section=section))
        current = section
    # A page that ends with a heading and no body still moves the active section.
    for line in text.split("\n"):
        found = heading_of(line)
        if found:
            current = found
    return segments, current


def load_txt(path: Path) -> list[Segment]:
    try:
        raw = path.read_text(encoding="utf-8-sig")
    except UnicodeDecodeError as exc:
        raise IngestionError("Text files must be UTF-8 encoded.", 422) from exc
    segments, _ = _segments_from_text(clean_text(raw), page=None, current=None)
    return segments


def load_pdf(path: Path) -> list[Segment]:
    try:
        reader = PdfReader(str(path))
        if reader.is_encrypted:
            raise IngestionError("Password-protected PDFs are not supported.", 422)
        raw_pages = [page.extract_text() or "" for page in reader.pages]
    except PyPdfError as exc:
        raise IngestionError("The PDF could not be read; it may be corrupted.", 422) from exc

    pages = strip_repeated_lines([clean_text(page) for page in raw_pages])
    segments: list[Segment] = []
    current: str | None = None
    for number, text in enumerate(pages, start=1):
        page_segments, current = _segments_from_text(text, page=number, current=current)
        segments.extend(page_segments)
    return segments


def _heading_level_style(paragraph: Paragraph) -> bool:
    style = (paragraph.style.name or "") if paragraph.style is not None else ""
    return style.lower().startswith(("heading", "title"))


def load_docx(path: Path) -> list[Segment]:
    try:
        document = DocxDocument(str(path))
    except Exception as exc:  # python-docx raises several unrelated error types
        raise IngestionError("The DOCX file could not be read; it may be corrupted.", 422) from exc

    segments: list[Segment] = []
    section: str | None = None
    buffer: list[str] = []

    def flush() -> None:
        body = "\n\n".join(part for part in buffer if part)
        if body:
            segments.append(Segment(text=body, page=None, section=section))
        buffer.clear()

    for block in document.iter_inner_content():
        if isinstance(block, Paragraph):
            text = clean_text(block.text)
            if not text:
                continue
            if _heading_level_style(block):
                flush()
                section = text
            else:
                buffer.append(text)
        elif isinstance(block, Table):
            for row in block.rows:
                cells = [clean_text(cell.text).replace("\n", " ") for cell in row.cells]
                line = " | ".join(cell for cell in cells if cell)
                if line:
                    buffer.append(line)
    flush()
    return segments


def load_document(path: Path) -> list[Segment]:
    """Pick the right loader from the file extension."""
    extension = path.suffix.lower()
    loaders = {".pdf": load_pdf, ".docx": load_docx, ".txt": load_txt}
    if extension not in loaders:
        raise IngestionError(f"Unsupported file type '{extension}'. Allowed: PDF, DOCX, TXT.", 415)
    segments = loaders[extension](path)
    if not segments:
        raise IngestionError(
            "No extractable text was found. Scanned PDFs need OCR, which is not supported yet.", 422
        )
    return segments
