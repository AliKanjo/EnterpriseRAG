"""Split segments into chunks that keep their source information."""

import re

from app.ingestion.models import Chunk, ChunkMetadata, Segment

_SENTENCE_END = re.compile(r"(?<=[.!?])\s+")


def _split_long(text: str, max_chars: int) -> list[str]:
    """Split one oversized paragraph by sentences, then by words as a last resort."""
    pieces: list[str] = []
    current = ""
    for sentence in _SENTENCE_END.split(text):
        while len(sentence) > max_chars:
            cut = sentence.rfind(" ", 0, max_chars)
            cut = cut if cut > 0 else max_chars
            if current:
                pieces.append(current)
                current = ""
            pieces.append(sentence[:cut].strip())
            sentence = sentence[cut:].strip()
        if current and len(current) + 1 + len(sentence) > max_chars:
            pieces.append(current)
            current = sentence
        else:
            current = f"{current} {sentence}".strip()
    if current:
        pieces.append(current)
    return pieces


def _tail(text: str, size: int) -> str:
    """Last `size` characters of text, starting at a word boundary."""
    if size <= 0 or len(text) <= size:
        return text if size > 0 else ""
    tail = text[-size:]
    space = tail.find(" ")
    return tail[space + 1 :] if space != -1 else tail


def split_text(text: str, max_chars: int, overlap: int) -> list[str]:
    """Pack paragraphs into pieces of at most about `max_chars` characters."""
    units: list[str] = []
    for paragraph in re.split(r"\n\s*\n", text):
        paragraph = paragraph.strip()
        if not paragraph:
            continue
        units.extend(_split_long(paragraph, max_chars) if len(paragraph) > max_chars else [paragraph])

    pieces: list[str] = []
    current = ""
    for unit in units:
        if current and len(current) + 2 + len(unit) > max_chars:
            pieces.append(current)
            current = unit
        else:
            current = f"{current}\n\n{unit}" if current else unit
    if current:
        pieces.append(current)

    # Overlap: start each later piece with the end of the previous one.
    if overlap > 0:
        for i in range(len(pieces) - 1, 0, -1):
            pieces[i] = f"{_tail(pieces[i - 1], overlap)} {pieces[i]}"
    return pieces


def chunk_segments(
    segments: list[Segment],
    *,
    document: str,
    document_id: str,
    department: str,
    effective_date: str | None = None,
    status: str = "active",
    max_chars: int = 1000,
    overlap: int = 150,
    min_chars: int = 20,
) -> list[Chunk]:
    """Chunk every segment separately so a chunk never crosses a page or section."""
    if max_chars <= overlap:
        raise ValueError("max_chars must be larger than overlap")

    chunks: list[Chunk] = []
    for segment in segments:
        for piece in split_text(segment.text, max_chars, overlap):
            if len(piece) < min_chars:
                continue
            index = len(chunks)
            chunks.append(
                Chunk(
                    chunk_id=f"{document_id}_c{index:04d}",
                    text=piece,
                    metadata=ChunkMetadata(
                        document=document,
                        document_id=document_id,
                        page=segment.page,
                        department=department,
                        section=segment.section,
                        chunk_index=index,
                        effective_date=effective_date,
                        status=status,
                    ),
                )
            )
    return chunks
