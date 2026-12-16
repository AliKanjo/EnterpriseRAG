"""Checking that a quoted passage really appears in its source."""

import re
import unicodedata

# Models often write typographic characters: a non-breaking hyphen in "six‑month", an en dash, a
# narrow no-break space. Quotes are compared after mapping them to their plain forms.
_DASHES = re.compile("[\u2010\u2011\u2012\u2013\u2014\u2212]")


def _normalise(text: str) -> str:
    text = unicodedata.normalize("NFKC", text)
    text = _DASHES.sub("-", text)
    text = text.lower().replace("“", '"').replace("”", '"').replace("’", "'").replace("‘", "'")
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
