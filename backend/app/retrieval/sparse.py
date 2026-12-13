"""Keyword (sparse) vectors for hybrid search.

Each word becomes one dimension, found by hashing the word. The value is a
saturated term frequency (BM25-style); Qdrant multiplies it by the word's IDF
(how rare it is across all chunks), so rare words like "VPN" or "4400" count more.
"""

import hashlib
import re
from collections import Counter

_STOPWORDS = {
    "a", "an", "the", "and", "or", "but", "if", "of", "to", "in", "on", "at", "for", "by", "with", "from",
    "as", "is", "are", "was", "were", "be", "been", "it", "its", "this", "that", "these", "those", "i", "me",
    "my", "we", "our", "you", "your", "he", "she", "they", "them", "their", "do", "does", "did", "can",
    "could", "would", "should", "will", "shall", "may", "must", "what", "which", "who", "how", "when", "where",
    "why", "not", "no", "so", "than", "then", "there", "about", "any", "all", "have", "has", "had",
}
_K1 = 1.2


def tokens(text: str) -> list[str]:
    words = re.findall(r"[a-z0-9@._-]+", text.lower())
    result = []
    for word in words:
        word = word.strip("._-")
        if not word or word in _STOPWORDS:
            continue
        if len(word) > 3 and word.endswith("s") and not word.endswith("ss"):
            word = word[:-1]  # very light plural handling: "days" -> "day"
        result.append(word)
    return result


def _index(token: str) -> int:
    return int(hashlib.md5(token.encode()).hexdigest()[:8], 16)


def _to_sparse(weights: dict[int, float]) -> tuple[list[int], list[float]]:
    indices = sorted(weights)
    return indices, [weights[i] for i in indices]


def encode_document(text: str) -> tuple[list[int], list[float]]:
    counts = Counter(tokens(text))
    weights: dict[int, float] = {}
    for token, tf in counts.items():
        index = _index(token)
        weights[index] = weights.get(index, 0.0) + tf * (_K1 + 1) / (tf + _K1)
    return _to_sparse(weights)


def encode_query(text: str) -> tuple[list[int], list[float]]:
    return _to_sparse({_index(token): 1.0 for token in set(tokens(text))})
