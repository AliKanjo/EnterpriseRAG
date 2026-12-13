"""One function per step of the workflow. Each takes the state and returns the changes."""

import dataclasses
import re

from pydantic import ValidationError

from app.ingestion.embeddings import Embedder
from app.llm.client import LLMClient, LLMError
from app.rag.citations import quote_in_source
from app.rag.prompts import REWRITE_PROMPT, SYSTEM_PROMPT, build_user_message, source_ids
from app.rag.schemas import Citation, LLMOutput, RagAnswer, RetrievedSource
from app.rag.state import RagState
from app.retrieval.reranker import Reranker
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
            source_id=sid, chunk_id=h.chunk_id, document=h.document, page=h.page, section=h.section,
            score=h.score, rerank_score=h.rerank_score,
        )
        for sid, h in zip(source_ids(hits), hits)
    ]


def _step(state: RagState, name: str) -> list[str]:
    return [*state.get("steps", []), name]


def _dedupe(queries: list[str]) -> list[str]:
    seen, result = set(), []
    for query in queries:
        key = query.lower().strip()
        if key and key not in seen:
            seen.add(key)
            result.append(query)
    return result


def _strength(hit: SearchHit) -> float:
    """Evidence strength used for the refuse-or-answer decision: semantic similarity.

    The cross-encoder score is used only for ordering. Measured on data/eval it is a poor
    refusal signal: it gave scores near 0 to several correct passages (docs/evaluation.md).
    """
    return hit.score


def _round_robin(ranked_lists: list[list[SearchHit]], limit: int) -> list[SearchHit]:
    """Take the 1st result of each list, then the 2nd of each, ... skipping duplicates."""
    selected: list[SearchHit] = []
    seen: set[str] = set()
    depth = 0
    while len(selected) < limit and any(depth < len(hits) for hits in ranked_lists):
        for hits in ranked_lists:
            if depth < len(hits) and hits[depth].chunk_id not in seen and len(selected) < limit:
                seen.add(hits[depth].chunk_id)
                selected.append(hits[depth])
        depth += 1
    return selected


class RagNodes:
    """Holds the dependencies (model, store, LLM, settings) the nodes need."""

    def __init__(
        self,
        embedder: Embedder,
        store: VectorStore,
        llm: LLMClient,
        *,
        reranker: Reranker | None = None,
        top_k: int = 5,
        candidates: int = 20,
        min_score: float = 0.55,
        hybrid: bool = True,
        query_rewriting: bool = False,
        max_retrieval_attempts: int = 2,
        max_generation_attempts: int = 2,
    ):
        self.embedder = embedder
        self.store = store
        self.llm = llm
        self.reranker = reranker
        self.top_k = top_k
        self.candidates = max(candidates, top_k)
        self.hybrid = hybrid
        self.query_rewriting = query_rewriting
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
        """Build the search queries: the question itself, plus LLM rewrites when enabled.

        Rewrites help with different wording and with questions about several topics
        (one query per topic). They only change what is searched, never who may see what:
        the access scope stays the one from the request.
        """
        queries = [state["question"]]
        if self.query_rewriting:
            queries += self._rewrite(state["question"])
        return {
            "queries": _dedupe(queries),
            "retrieval_attempts": 0,
            "generation_attempts": 0,
            "hits": [],
            "best_score": 0.0,
            "steps": _step(state, "analyze"),
        }

    def _rewrite(self, question: str) -> list[str]:
        try:
            reply = self.llm.generate_json(REWRITE_PROMPT, f"Question: {question}")
        except LLMError:
            return []  # rewriting is an extra; the original question is still searched
        raw = reply.get("queries") if isinstance(reply, dict) else None
        if not isinstance(raw, list):
            return []
        return [q.strip()[:200] for q in raw if isinstance(q, str) and q.strip()][:3]

    def retrieve(self, state: RagState) -> dict:
        """Search only the user's documents, once per query."""
        results = []
        for query in state["queries"]:
            results.append(
                self.store.search(
                    self.embedder.embed_query(query),
                    state["scope"],
                    top_k=self.candidates,
                    department=state.get("department"),
                    query_text=query if self.hybrid else None,
                )
            )
        return {
            "candidates": results,
            "retrieval_attempts": state["retrieval_attempts"] + 1,
            "steps": _step(state, "retrieve"),
        }

    def rerank(self, state: RagState) -> dict:
        """Order candidates (cross-encoder if available), then pick the final evidence.

        Each query's results are scored against that query, and the final list takes
        the best result of each query in turn, so a question about two topics keeps
        evidence for both. The better of this attempt and an earlier one is kept.
        """
        ranked_lists = []
        for query, hits in zip(state["queries"], state["candidates"]):
            if self.reranker and hits:
                scores = self.reranker.score(query, [h.text for h in hits])
                hits = [dataclasses.replace(h, rerank_score=s) for h, s in zip(hits, scores)]
                hits.sort(key=lambda h: h.rerank_score, reverse=True)
            else:
                hits = sorted(hits, key=lambda h: h.score, reverse=True)
            ranked_lists.append(hits)

        selected = _round_robin(ranked_lists, self.top_k)
        strength = max((_strength(h) for h in selected), default=0.0)
        changes: dict = {"steps": _step(state, "rerank")}
        if strength > state.get("best_score", 0.0) or not state.get("hits"):
            changes.update(hits=selected, best_score=strength)
        return changes

    def rewrite_query(self, state: RagState) -> dict:
        """Retry with a keyword-only version of the question."""
        words = re.findall(r"[A-Za-z0-9'-]+", state["question"])
        keywords = [w for w in words if w.lower() not in _FILLER]
        query = " ".join(keywords) or state["question"]
        return {"queries": [query], "steps": _step(state, "rewrite_query")}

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
