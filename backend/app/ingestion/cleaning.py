"""Text cleaning and section detection."""

import re
import unicodedata

_CONTROL_CHARS = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")
_HYPHEN_BREAK = re.compile(r"([a-z])-\n([a-z])")
_LIST_START = re.compile(r"^([-*•]|\d+[.)])\s")
_NUMBERED_HEADING = re.compile(r"^\d+(?:\.\d+)*[.)]?\s+[A-Z]\S.{0,80}$")
_MARKDOWN_HEADING = re.compile(r"^#{1,6}\s+(\S.*)$")
_CAPS_HEADING = re.compile(r"^[A-Z][A-Z &/-]{3,60}$")
_PAGE_NUMBER_LINE = re.compile(r"^(page\s+)?\d+(\s*(of|/)\s*\d+)?$", re.IGNORECASE)


def clean_text(text: str) -> str:
    """Normalise unicode, drop control characters and tidy whitespace.

    Line breaks are kept, because they are needed to find headings later.
    """
    text = unicodedata.normalize("NFKC", text)
    text = text.replace("­", "")  # soft hyphen
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    text = _CONTROL_CHARS.sub("", text)
    text = _HYPHEN_BREAK.sub(r"\1\2", text)  # "vaca-\ntion" -> "vacation"
    lines = [re.sub(r"[ \t]+", " ", line).strip() for line in text.split("\n")]
    text = "\n".join(lines)
    return re.sub(r"\n{3,}", "\n\n", text).strip()


def unwrap_lines(text: str) -> str:
    """Join hard-wrapped lines of one paragraph into a single line.

    Blank lines stay as paragraph breaks. A line that starts a list item
    keeps its own line.
    """
    paragraphs = []
    for block in re.split(r"\n\s*\n", text):
        out: list[str] = []
        for line in block.split("\n"):
            if not line:
                continue
            if out and not _LIST_START.match(line):
                out[-1] += " " + line
            else:
                out.append(line)
        if out:
            paragraphs.append("\n".join(out))
    return "\n\n".join(paragraphs)


def heading_of(line: str) -> str | None:
    """Return the heading text if the line looks like a section heading."""
    line = line.strip()
    if not line or len(line) > 90:
        return None
    markdown = _MARKDOWN_HEADING.match(line)
    if markdown:
        return markdown.group(1).strip()
    if _NUMBERED_HEADING.match(line) and not line.endswith((".", ",", ";", ":")):
        return line
    if _CAPS_HEADING.match(line):
        return line
    return None


def split_sections(text: str, current: str | None = None) -> list[tuple[str | None, str]]:
    """Split text into (section, body) pairs.

    `current` is the section that was active at the start of the text, so a
    section that continues onto a new PDF page keeps its name.
    """
    result: list[tuple[str | None, str]] = []
    body: list[str] = []
    for line in text.split("\n"):
        found = heading_of(line)
        if found:
            if any(part.strip() for part in body):
                result.append((current, "\n".join(body).strip()))
            body = []
            current = found
        else:
            body.append(line)
    if any(part.strip() for part in body):
        result.append((current, "\n".join(body).strip()))
    return result


def strip_repeated_lines(pages: list[str]) -> list[str]:
    """Remove running headers, footers and page numbers from PDF pages.

    A line counts as a header or footer when it appears in the first or last
    two lines of at least 60% of the pages (needs 3+ pages). Digits are ignored
    only for lines that contain the word "page" (for example "Acme - Page 3"),
    so ordinary lines such as "Step 1" and "Step 2" are never treated as repeats.
    Bare page-number lines are always removed.
    """

    def normalise(line: str) -> str:
        key = line.strip().lower()
        if re.search(r"\bpage\b", key):
            key = re.sub(r"\d+", "#", key)
        return key

    page_lines = [[line for line in page.split("\n")] for page in pages]
    repeated: set[str] = set()
    if len(pages) >= 3:
        counts: dict[str, int] = {}
        for lines in page_lines:
            nonblank = [line for line in lines if line.strip()]
            edge = nonblank[:2] + nonblank[-2:]
            for key in {normalise(line) for line in edge}:
                counts[key] = counts.get(key, 0) + 1
        repeated = {key for key, n in counts.items() if n >= 0.6 * len(pages)}

    cleaned = []
    for lines in page_lines:
        kept = [
            line
            for line in lines
            if not (_PAGE_NUMBER_LINE.match(line.strip()) or normalise(line) in repeated and line.strip())
        ]
        cleaned.append("\n".join(kept))
    return cleaned
