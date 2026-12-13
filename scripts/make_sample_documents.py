"""Create the binary sample documents (PDF and DOCX) in data/sample_documents/.

The text documents are kept as plain files; these two are generated so they can be reviewed
and changed as text. Run from the repository root:

    python scripts/make_sample_documents.py

The PDF is written directly (no extra library); the DOCX uses python-docx, a backend dependency.
"""

from datetime import datetime
from pathlib import Path

from docx import Document

OUT = Path(__file__).resolve().parents[1] / "data" / "sample_documents"

CODE_OF_CONDUCT_PAGES = [
    [
        "Acme Corp Code of Conduct 2026",
        "",
        "1. Purpose",
        "This Code of Conduct applies to all employees, contractors and board members of Acme Corp.",
        "",
        "2. Gifts and Hospitality",
        "Employees may accept gifts with a value of up to 50 dollars from business partners.",
        "Any gift above 50 dollars must be declared to the Compliance team within five working days.",
        "Cash gifts and gift cards may never be accepted, whatever their value.",
        "",
        "3. Conflicts of Interest",
        "Employees must disclose any financial interest in a supplier, customer or competitor",
        "to their manager and to Compliance.",
        "Side jobs require written approval from HR before they start.",
    ],
    [
        "4. Reporting Concerns",
        "Concerns about misconduct can be reported to a manager, to Compliance or anonymously",
        "through the Ethics Hotline at 0800 555 0199.",
        "The company does not tolerate retaliation against anyone who reports a concern in good faith.",
        "",
        "5. Social Media",
        "Employees may not publish confidential company information on social media.",
        "Only the Communications team may speak for the company in public.",
        "",
        "6. Anti-Bribery",
        "Offering or accepting bribes is forbidden. Facilitation payments are not allowed in any country.",
    ],
]


def _pdf_text(value: str) -> str:
    return value.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")


def write_pdf(path: Path, pages: list[list[str]]) -> None:
    """A minimal valid PDF: one Helvetica font, one text stream per page, page numbers in the footer."""
    objects: list[bytes] = []

    def add(body: str) -> int:
        objects.append(body.encode("latin-1"))
        return len(objects)

    font = add("<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>")
    pages_id = len(objects) + 1 + 2 * len(pages)  # reserved after the page objects
    page_ids = []
    for number, lines in enumerate(pages, start=1):
        ops = ["BT", "/F1 11 Tf", "14 TL", "56 790 Td"]
        for line in lines:
            ops.append(f"({_pdf_text(line)}) Tj T*")
        ops += ["ET", "BT", "/F1 9 Tf", f"290 30 Td (Page {number} of {len(pages)}) Tj", "ET"]
        stream = "\n".join(ops)
        content = add(f"<< /Length {len(stream.encode('latin-1'))} >>\nstream\n{stream}\nendstream")
        page_ids.append(add(
            f"<< /Type /Page /Parent {pages_id} 0 R /MediaBox [0 0 595 842] "
            f"/Resources << /Font << /F1 {font} 0 R >> >> /Contents {content} 0 R >>"
        ))
    kids = " ".join(f"{i} 0 R" for i in page_ids)
    assert add(f"<< /Type /Pages /Kids [{kids}] /Count {len(page_ids)} >>") == pages_id
    catalog = add(f"<< /Type /Catalog /Pages {pages_id} 0 R >>")

    out = bytearray(b"%PDF-1.4\n")
    offsets = []
    for number, body in enumerate(objects, start=1):
        offsets.append(len(out))
        out += f"{number} 0 obj\n".encode() + body + b"\nendobj\n"
    xref = len(out)
    out += f"xref\n0 {len(objects) + 1}\n0000000000 65535 f \n".encode()
    out += "".join(f"{offset:010d} 00000 n \n" for offset in offsets).encode()
    out += f"trailer\n<< /Size {len(objects) + 1} /Root {catalog} 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode()
    path.write_bytes(bytes(out))


def write_onboarding(path: Path) -> None:
    doc = Document()
    doc.add_paragraph("Acme Corp Onboarding Guide 2026")
    sections = [
        ("First Day", [
            "New employees start at 9:00 on their first day and collect their access badge from reception.",
            "Their manager introduces them to an onboarding buddy who supports them during the first three months.",
        ]),
        ("Equipment", [
            "Each new employee receives a laptop and a headset on the first day.",
            "Laptops are replaced every three years.",
        ]),
        ("Probation", ["The probation period lasts three months."]),
        ("Mandatory Training", [
            "New employees must complete the security awareness training within 30 days of their start date.",
            "Code of Conduct training must be completed within the first 60 days.",
        ]),
        ("Payroll", [
            "Salaries are paid on the 25th of each month.",
            "Bank details must be entered in the HR portal before the first payroll date.",
        ]),
    ]
    for heading, paragraphs in sections:
        doc.add_heading(heading, level=1)
        for text in paragraphs:
            doc.add_paragraph(text)
    doc.add_heading("Contacts", level=1)
    table = doc.add_table(rows=1, cols=2)
    table.rows[0].cells[0].text, table.rows[0].cells[1].text = "Topic", "Contact"
    for topic, contact in [
        ("IT equipment", "IT help desk, extension 4400"),
        ("Payroll questions", "payroll@acme.example"),
        ("Badge and building access", "Reception"),
    ]:
        cells = table.add_row().cells
        cells[0].text, cells[1].text = topic, contact
    doc.core_properties.created = datetime(2026, 2, 1)  # fixed, so regenerating gives the same file
    doc.save(str(path))


if __name__ == "__main__":
    write_pdf(OUT / "Code_of_Conduct_2026.pdf", CODE_OF_CONDUCT_PAGES)
    write_onboarding(OUT / "Onboarding_Guide_2026.docx")
    print("Wrote Code_of_Conduct_2026.pdf and Onboarding_Guide_2026.docx")
