"""Basic RAG pipeline: retrieve, check the evidence is relevant enough, generate, check citations.

Phase 5 turns these steps into a LangGraph workflow; the logic stays the same.
"""

import re

from pydantic import ValidationError

from app.ingestion.embeddings import Embedder
from app.llm.client import LLMClient, LLMError
from app.rag.prompts import SYSTEM_PROMPT, build_user_message, source_ids
from app.rag.schemas import Citation, LLMOutput, RagAnswer, RetrievedSource
from app.retrieval.vector_store import SearchHit, VectorStore
from app.security.access import AccessScope

NO_EVIDENCE = (
    "I couldn't find sufficient evidence in the available company documents "
    "to answer this question reliably."
)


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


def _sources(hits: list[SearchHit]) -> list[RetrievedSource]:
    return [
        RetrievedSource(
            source_id=sid, chunk_id=h.chunk_id, document=h.document, page=h.page, section=h.section, score=h.score
        )
        for sid, h in zip(source_ids(hits), hits)
    ]


def _abstain(explanation: str, hits: list[SearchHit]) -> RagAnswer:
    return RagAnswer(
        status="insufficient_evidence",
        answer=None,
        citations=[],
        explanation=f"{NO_EVIDENCE} {explanation}".strip(),
        sources=_sources(hits),
    )


def answer_question(
    question: str,
    scope: AccessScope,
    *,
    embedder: Embedder,
    store: VectorStore,
    llm: LLMClient,
    top_k: int = 5,
    min_score: float = 0.55,
) -> RagAnswer:
    # 1. Retrieve, only from documents the user may read.
    hits = store.search(embedder.embed_query(question), scope, top_k=top_k)

    # 2. Cheap relevance gate: refuse before calling the LLM when nothing is close enough.
    if not hits or hits[0].score < min_score:
        return _abstain("No sufficiently relevant passages were found.", hits)

    # 3. Generate from the evidence only. Invalid output is treated as "no answer".
    try:
        output = LLMOutput.model_validate(llm.generate_json(SYSTEM_PROMPT, build_user_message(question, hits)))
    except (LLMError, ValidationError) as exc:
        raise LLMError("The language model returned an unusable response.") from exc

    if output.status == "insufficient_evidence":
        return _abstain(output.explanation, hits)

    # 4. Keep only citations whose source exists and whose quote is really in it.
    by_id = dict(zip(source_ids(hits), hits))
    citations = []
    for cited in output.citations:
        hit = by_id.get(cited.source_id.strip())
        if hit and quote_in_source(cited.quote, hit.text):
            citations.append(
                Citation(
                    source_id=cited.source_id.strip(), chunk_id=hit.chunk_id, document=hit.document,
                    document_id=hit.document_id, page=hit.page, section=hit.section, quote=cited.quote,
                )
            )

    # 5. An answer without at least one verified citation is not returned.
    if not citations or not output.answer.strip():
        return _abstain("The generated answer could not be backed by a verified citation.", hits)

    return RagAnswer(
        status="answered", answer=output.answer.strip(), citations=citations, explanation=None, sources=_sources(hits)
    )
