"""Checking that a quoted passage really appears in its source."""

import re


def _normalise(text: str) -> str:
    text = text.lower().replace("“", '"').replace("”", '"').replace("’", "'")
    text = re.sub(r"\s+", " ", text)
    return text.strip(" .\"'…")


def quote_in_source(quote: str, source_text: str) -> bool:
    """True if the quote really appears in the source (ignoring case, spacing and edge punctuation).

    A quote with "..." in the middle is accepted when every part appears in order.
    """
    parts = [_normalise(p) for p in re.split(r"\.\.\.|…", quote)]
    parts = [p for p in parts if p]
    if not parts or sum(len(p) for p in parts) < 8:
        return False
    haystack = _normalise(source_text)
    position = 0
    for part in parts:
        found = haystack.find(part, position)
        if found == -1:
            return False
        position = found + len(part)
    return True
