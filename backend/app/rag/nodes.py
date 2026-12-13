"""One function per step of the workflow. Each takes the state and returns the changes."""

import re

from pydantic import ValidationError

from app.ingestion.embeddings import Embedder
from app.llm.client import LLMClient, LLMError
from app.rag.citations import quote_in_source
from app.rag.prompts import SYSTEM_PROMPT, build_user_message, source_ids
from app.rag.schemas import Citation, LLMOutput, RagAnswer, RetrievedSource
from app.rag.state import RagState
from app.retrieval.vector_store import SearchHit, VectorStore

NO_EVIDENCE = (
    "I couldn't find sufficient evidence in the available company documents "
    "to answer this question reliably."
)

# Words that carry little meaning for search; removed when a retry simplifies the query.
_FILLER = {
    "a", "an", "the", "i", "me", "my", "we", "our", "you", "your", "do", "does", "did", "can", "could",
    "would", "should", "is", "are", "am", "was", "were", "be", "to", "of", "for", "in", "on", "at", "it",
    "what", "which", "who", "whom", "how", "when", "where", "why", "please", "tell", "about", "there", "any",
}


def _sources(hits: list[SearchHit]) -> list[RetrievedSource]:
    return [
        RetrievedSource(
            source_id=sid, chunk_id=h.chunk_id, document=h.document, page=h.page, section=h.section, score=h.score
        )
        for sid, h in zip(source_ids(hits), hits)
    ]


def _step(state: RagState, name: str) -> list[str]:
    return [*state.get("steps", []), name]


class RagNodes:
    """Holds the dependencies (model, store, LLM, settings) the nodes need."""

    def __init__(
        self,
        embedder: Embedder,
        store: VectorStore,
        llm: LLMClient,
        *,
        top_k: int = 5,
        min_score: float = 0.55,
        max_retrieval_attempts: int = 2,
        max_generation_attempts: int = 2,
    ):
        self.embedder = embedder
        self.store = store
        self.llm = llm
        self.top_k = top_k
        self.min_score = min_score
        self.max_retrieval_attempts = max_retrieval_attempts
        self.max_generation_attempts = max_generation_attempts

    # ---------- nodes ----------

    def validate(self, state: RagState) -> dict:
        """Refuse early when there is no question or the user may read no documents."""
        question = re.sub(r"\s+", " ", state.get("question", "")).strip()
        changes: dict = {"question": question, "steps": _step(state, "validate")}
        if not question:
            changes["abstain_reason"] = "The question is empty."
        elif not state["scope"].allowed_document_ids:
            changes["abstain_reason"] = "You do not have access to any documents."
        return changes

    def analyze(self, state: RagState) -> dict:
        """Prepare the search query. Phase 6 adds LLM query rewriting here."""
        return {
            "query": state["question"],
            "retrieval_attempts": 0,
            "generation_attempts": 0,
            "hits": [],
            "best_score": 0.0,
            "steps": _step(state, "analyze"),
        }

    def retrieve(self, state: RagState) -> dict:
        """Search only the user's documents. Keep the better of this and any earlier attempt."""
        hits = self.store.search(self.embedder.embed_query(state["query"]), state["scope"], top_k=self.top_k)
        best = hits[0].score if hits else 0.0
        changes: dict = {"retrieval_attempts": state["retrieval_attempts"] + 1, "steps": _step(state, "retrieve")}
        if best > state.get("best_score", 0.0) or not state.get("hits"):
            changes.update(hits=hits, best_score=best)
        return changes

    def rerank(self, state: RagState) -> dict:
        """Order the evidence. Phase 6 replaces this with a cross-encoder."""
        hits = sorted(state["hits"], key=lambda h: h.score, reverse=True)
        return {"hits": hits, "steps": _step(state, "rerank")}

    def rewrite_query(self, state: RagState) -> dict:
        """Retry with a keyword-only version of the question (Phase 6: LLM rewriting)."""
        words = re.findall(r"[A-Za-z0-9'-]+", state["question"])
        keywords = [w for w in words if w.lower() not in _FILLER]
        query = " ".join(keywords) or state["question"]
        return {"query": query, "steps": _step(state, "rewrite_query")}

    def generate(self, state: RagState) -> dict:
        """Ask the LLM for an answer using only the retrieved evidence."""
        user = build_user_message(state["question"], state["hits"])
        if state.get("feedback"):
            user += f"\n\nNote: {state['feedback']}"
        try:
            output = LLMOutput.model_validate(self.llm.generate_json(SYSTEM_PROMPT, user))
        except (LLMError, ValidationError) as exc:
            raise LLMError("The language model returned an unusable response.") from exc
        return {
            "llm_output": output,
            "generation_attempts": state["generation_attempts"] + 1,
            "steps": _step(state, "generate"),
        }

    def check_citations(self, state: RagState) -> dict:
        """Keep only citations that name a retrieved source and quote it exactly."""
        output = state["llm_output"]
        changes: dict = {"steps": _step(state, "check_citations"), "citations": []}
        if output.status == "insufficient_evidence":
            changes["abstain_reason"] = output.explanation
            return changes

        by_id = dict(zip(source_ids(state["hits"]), state["hits"]))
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
        changes["citations"] = citations
        if not citations or not output.answer.strip():
            changes["feedback"] = (
                "Your previous answer could not be verified. Every citation must use a source id from the list "
                "and a quote copied exactly from that source. If the sources do not answer the question, "
                "return status insufficient_evidence."
            )
            changes["abstain_reason"] = "The generated answer could not be backed by a verified citation."
        return changes

    def respond(self, state: RagState) -> dict:
        answer = RagAnswer(
            status="answered",
            answer=state["llm_output"].answer.strip(),
            citations=state["citations"],
            explanation=None,
            sources=_sources(state["hits"]),
            steps=_step(state, "respond"),
        )
        return {"result": answer, "steps": answer.steps}

    def abstain(self, state: RagState) -> dict:
        reason = state.get("abstain_reason") or "No sufficiently relevant passages were found."
        answer = RagAnswer(
            status="insufficient_evidence",
            answer=None,
            citations=[],
            explanation=f"{NO_EVIDENCE} {reason}".strip(),
            sources=_sources(state.get("hits", [])),
            steps=_step(state, "abstain"),
        )
        return {"result": answer, "steps": answer.steps}

    # ---------- routing decisions ----------

    def after_validate(self, state: RagState) -> str:
        return "abstain" if state.get("abstain_reason") else "analyze"

    def after_rerank(self, state: RagState) -> str:
        """Evidence check: enough relevance -> generate; otherwise retry once, then abstain."""
        if state["hits"] and state["best_score"] >= self.min_score:
            return "generate"
        if state["retrieval_attempts"] < self.max_retrieval_attempts:
            return "rewrite_query"
        return "abstain"

    def after_citations(self, state: RagState) -> str:
        output = state["llm_output"]
        if output.status == "insufficient_evidence":
            return "abstain"
        if state["citations"] and output.answer.strip():
            return "respond"
        if state["generation_attempts"] < self.max_generation_attempts:
            return "generate"
        return "abstain"
