from pathlib import Path

import pytest
from docx import Document
from reportlab.lib.pagesizes import A4
from reportlab.pdfgen import canvas

from app.ingestion.chunking import chunk_segments, split_text
from app.ingestion.cleaning import clean_text, heading_of, split_sections, strip_repeated_lines, unwrap_lines
from app.ingestion.loaders import load_document
from app.ingestion.models import IngestionError, Segment
from app.ingestion.pipeline import ingest_file
from app.ingestion.validation import safe_filename, validate_content, validate_extension

SAMPLE = Path(__file__).resolve().parent.parent / "data" / "sample_documents" / "HR_Policy_2026.txt"


# ---------- cleaning ----------

def test_clean_text_fixes_hyphenation_and_whitespace():
    assert clean_text("vaca-\ntion   days\r\n\r\n\r\n\r\nend\x00") == "vacation days\n\nend"


def test_unwrap_lines_joins_paragraph_but_keeps_lists():
    text = "Employees receive\n20 days.\n\n- one\n- two"
    assert unwrap_lines(text) == "Employees receive 20 days.\n\n- one\n- two"


@pytest.mark.parametrize(
    "line,expected",
    [
        ("4.2 Annual Leave", "4.2 Annual Leave"),
        ("## Remote Work", "Remote Work"),
        ("ANNUAL LEAVE", "ANNUAL LEAVE"),
        ("4.2 Employees get leave.", None),
        ("Employees receive 20 days", None),
    ],
)
def test_heading_detection(line, expected):
    assert heading_of(line) == expected


def test_split_sections_keeps_continuing_section():
    result = split_sections("more text", current="4.2 Annual Leave")
    assert result == [("4.2 Annual Leave", "more text")]


def test_strip_repeated_lines_removes_header_footer_and_page_numbers():
    pages = [
        f"Acme Confidential\nTopic {i} first line.\nMiddle line {i}.\nAnother line {i}.\nTopic {i} last line.\nPage {i}"
        for i in range(1, 5)
    ]
    cleaned = strip_repeated_lines(pages)
    assert all("Acme Confidential" not in page and "Page" not in page for page in cleaned)
    assert all(f"Topic {i} first line." in cleaned[i - 1] for i in range(1, 5))


# ---------- chunking ----------

def test_split_text_respects_max_and_overlaps():
    text = " ".join(f"Sentence number {i} is here." for i in range(60))
    pieces = split_text(text, max_chars=200, overlap=40)
    assert len(pieces) > 1
    assert all(len(p) <= 200 + 40 + 1 for p in pieces)
    assert pieces[0][-15:] in pieces[1]


def test_chunks_keep_metadata_and_do_not_cross_pages():
    segments = [
        Segment("A" * 30 + " first page text.", page=1, section="1 Intro"),
        Segment("B" * 30 + " second page text.", page=2, section="1 Intro"),
    ]
    chunks = chunk_segments(segments, document="d.pdf", document_id="doc_1", department="HR")
    assert [c.metadata.page for c in chunks] == [1, 2]
    assert chunks[0].chunk_id == "doc_1_c0000"
    assert chunks[1].metadata.chunk_index == 1
    assert chunks[0].to_dict()["metadata"]["department"] == "HR"


def test_chunk_segments_rejects_bad_sizes():
    with pytest.raises(ValueError):
        chunk_segments([], document="d", document_id="x", department="HR", max_chars=100, overlap=100)


# ---------- loaders ----------

def test_txt_sample_document_sections():
    chunks = ingest_file(SAMPLE, document="HR_Policy_2026.txt", document_id="doc_001", department="HR")
    leave = [c for c in chunks if c.metadata.section == "4.2 Annual Leave"]
    assert leave and "20 working days" in " ".join(c.text for c in leave)
    assert all(c.metadata.page is None for c in chunks)


def test_docx_loader_uses_headings_and_tables(tmp_path):
    doc = Document()
    doc.add_heading("Expenses", level=1)
    doc.add_paragraph("Meals are reimbursed up to 30 dollars per day.")
    table = doc.add_table(rows=1, cols=2)
    table.rows[0].cells[0].text = "Hotel"
    table.rows[0].cells[1].text = "150 per night"
    path = tmp_path / "expenses.docx"
    doc.save(path)

    segments = load_document(path)
    assert segments[0].section == "Expenses"
    assert "Meals are reimbursed" in segments[0].text
    assert "Hotel | 150 per night" in segments[0].text


def test_pdf_loader_keeps_page_numbers(tmp_path):
    path = tmp_path / "policy.pdf"
    pdf = canvas.Canvas(str(path), pagesize=A4)
    pdf.drawString(72, 750, "4.2 Annual Leave")
    pdf.drawString(72, 730, "Full-time employees receive 20 working days of annual leave.")
    pdf.showPage()
    pdf.drawString(72, 750, "Unused leave may be carried over for three months.")
    pdf.showPage()
    pdf.save()

    segments = load_document(path)
    assert [s.page for s in segments] == [1, 2]
    assert segments[0].section == "4.2 Annual Leave"
    assert segments[1].section == "4.2 Annual Leave"  # section continues onto page 2


def test_empty_pdf_is_rejected_as_scanned(tmp_path):
    path = tmp_path / "blank.pdf"
    pdf = canvas.Canvas(str(path))
    pdf.showPage()
    pdf.save()
    with pytest.raises(IngestionError) as error:
        load_document(path)
    assert error.value.status_code == 422


def test_non_utf8_text_is_rejected(tmp_path):
    path = tmp_path / "bad.txt"
    path.write_bytes(b"\xff\xfe\x00bad")
    with pytest.raises(IngestionError):
        load_document(path)


# ---------- validation ----------

def test_safe_filename_blocks_paths():
    assert safe_filename("../../etc/passwd") == "passwd"
    assert safe_filename("HR Policy (final).pdf") == "HR Policy _final_.pdf"


def test_validate_extension_and_content(tmp_path):
    with pytest.raises(IngestionError):
        validate_extension("virus.exe")
    fake = tmp_path / "fake.pdf"
    fake.write_bytes(b"not a pdf")
    with pytest.raises(IngestionError):
        validate_content(fake, ".pdf")
