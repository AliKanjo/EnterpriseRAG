"""Cross-encoder reranking: read the question and each passage together and score the pair.

More accurate than vector similarity, but slower, so it only runs on the candidates
that the search already found.
"""

import math
from typing import Protocol


class Reranker(Protocol):
    def score(self, query: str, passages: list[str]) -> list[float]:
        """Relevance between 0 and 1 for each passage."""
        ...


class CrossEncoderReranker:
    def __init__(self, model_name: str = "cross-encoder/ms-marco-MiniLM-L-6-v2"):
        from sentence_transformers import CrossEncoder

        self._model = CrossEncoder(model_name)

    def score(self, query: str, passages: list[str]) -> list[float]:
        if not passages:
            return []
        logits = self._model.predict([(query, p) for p in passages], show_progress_bar=False)
        return [1 / (1 + math.exp(-float(x))) for x in logits]
