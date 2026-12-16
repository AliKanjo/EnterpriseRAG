"""One function per step of the workflow. Each takes the state and returns the changes."""

import dataclasses
import re

from pydantic import ValidationError

from app.ingestion.embeddings import Embedder
from app.llm.client import LLMClient, LLMError
from app.rag.citations import quote_in_source
from app.rag.prompts import (
    EVIDENCE_PROMPT,
    REWRITE_PROMPT,
    SYSTEM_PROMPT,
    VERIFY_PROMPT,
    build_user_message,
    build_verify_message,
    source_ids,
)
from app.rag.schemas import (
    Citation,
    Claim,
    ClaimChecks,
    Conflict,
    ConflictSource,
    EvidenceVerdict,
    LLMOutput,
    RagAnswer,
    RetrievedSource,
)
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
            score=h.score, rerank_score=h.rerank_score, effective_date=h.effective_date, status=h.status,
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
        evidence_check: bool = False,
        claim_verification: bool = False,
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
        self.evidence_check = evidence_check
        self.claim_verification = claim_verification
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
            # Superseded documents keep their place in the top results (they can answer questions
            # about old rules), but within the top K they come after active ones, so the current
            # policy is read first.
            window = sorted(hits[: self.top_k], key=lambda h: h.status == "superseded")
            hits = window + hits[self.top_k :]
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

    def check_evidence(self, state: RagState) -> dict:
        """Independent sufficiency check: a separate LLM call that only judges the evidence.

        It does not write the answer, so it cannot talk itself into one. A model's own
        confidence in its answer is never used as proof.
        """
        reply = self._call(EVIDENCE_PROMPT, build_user_message(state["question"], state["hits"]))
        try:
            verdict = EvidenceVerdict.model_validate(reply)
        except ValidationError as exc:
            raise LLMError("The evidence check returned an unusable response.") from exc
        changes: dict = {"evidence_sufficient": verdict.sufficient, "steps": _step(state, "check_evidence")}
        if not verdict.sufficient:
            missing = (verdict.missing or "").strip().rstrip(".")
            # The evidence check names what is missing as a short phrase, e.g. "Revenue figure for 2025".
            changes["abstain_reason"] = (
                f"Missing information: {missing}." if missing
                else "The retrieved passages do not contain the answer."
            )
        return changes

    def generate(self, state: RagState) -> dict:
        """Ask the LLM for an answer using only the retrieved evidence."""
        user = build_user_message(state["question"], state["hits"])
        if state.get("feedback"):
            user += f"\n\nNote: {state['feedback']}"
        try:
            output = LLMOutput.model_validate(self._call(SYSTEM_PROMPT, user))
        except ValidationError as exc:
            raise LLMError("The language model returned an unusable response.") from exc
        return {
            "llm_output": output,
            "generation_attempts": state["generation_attempts"] + 1,
            "abstain_reason": "",
            "steps": _step(state, "generate"),
        }

    def check_citations(self, state: RagState) -> dict:
        """Mechanical check of every claim: each needs a citation that names a retrieved
        source and quotes it word for word. Also validates the reported conflicts."""
        output = state["llm_output"]
        changes: dict = {"steps": _step(state, "check_citations"), "claims": [], "conflicts": []}
        if output.status == "insufficient_evidence":
            changes["abstain_reason"] = output.explanation
            return changes

        by_id = dict(zip(source_ids(state["hits"]), state["hits"]))
        claims: list[Claim] = []
        failed: list[str] = []
        for llm_claim in output.claim_list():
            citations = []
            for cited in llm_claim.citations:
                source_id = cited.source_id.strip()
                hit = by_id.get(source_id)
                if hit and quote_in_source(cited.quote, hit.text):
                    citations.append(_citation(source_id, hit, cited.quote))
            if citations:
                claims.append(Claim(text=llm_claim.text.strip(), citations=citations))
            else:
                failed.append(llm_claim.text.strip())

        changes["conflicts"] = _valid_conflicts(output, by_id)
        if failed or not claims:
            changes["claims"] = []
            changes["feedback"] = (
                "Your previous answer could not be verified. Every claim needs a citation with a source id from "
                "the list and a quote copied exactly from that source."
                + (" Unverified claims: " + " | ".join(failed) if failed else "")
                + " If the sources do not answer the question, return status insufficient_evidence."
            )
            changes["abstain_reason"] = "The generated answer could not be backed by verified citations."
        else:
            changes["claims"] = claims
        return changes

    def verify_claims(self, state: RagState) -> dict:
        """Second LLM call: does each quote actually support its claim? (A real quote can
        still be used to support something it does not say.)"""
        claims = state["claims"]
        message = build_verify_message(
            [(c.text, [(ct.source_id, ct.quote) for ct in c.citations]) for c in claims], state["hits"]
        )
        try:
            checks = ClaimChecks.model_validate(self._call(VERIFY_PROMPT, message))
        except ValidationError as exc:
            raise LLMError("The claim verification returned an unusable response.") from exc
        supported = {r.claim for r in checks.results if r.supported}
        unsupported = [c.text for i, c in enumerate(claims, start=1) if i not in supported]  # missing = unsupported
        changes: dict = {"steps": _step(state, "verify_claims"), "unsupported_claims": unsupported}
        if unsupported:
            changes["feedback"] = (
                "These claims were not supported by the evidence you quoted: " + " | ".join(unsupported)
                + ". Remove them or cite text that states them."
            )
            changes["abstain_reason"] = "Parts of the generated answer were not supported by the cited evidence."
        return changes

    def respond(self, state: RagState) -> dict:
        claims: list[Claim] = state["claims"]
        citations: list[Citation] = []
        seen: set[tuple[str, str]] = set()
        for claim in claims:
            for citation in claim.citations:
                key = (citation.chunk_id, citation.quote)
                if key not in seen:
                    seen.add(key)
                    citations.append(citation)

        warnings = []
        for citation in citations:
            if citation.status == "superseded":
                when = f", effective {citation.effective_date}" if citation.effective_date else ""
                warning = (
                    f"{citation.document}{when} is marked as superseded; information from it may be outdated."
                )
                if warning not in warnings:
                    warnings.append(warning)
        if state.get("conflicts"):
            warnings.append("The documents disagree on part of this question; see the conflicts listed.")

        answer = RagAnswer(
            status="answered",
            answer=" ".join(c.text for c in claims),
            claims=claims,
            citations=citations,
            conflicts=state.get("conflicts", []),
            warnings=warnings,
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

    def _call(self, system: str, user: str) -> dict:
        reply = self.llm.generate_json(system, user)
        if not isinstance(reply, dict):
            raise LLMError("The language model did not return a JSON object.")
        return reply

    # ---------- routing decisions ----------

    def after_validate(self, state: RagState) -> str:
        return "abstain" if state.get("abstain_reason") else "analyze"

    def _retry_or_abstain(self, state: RagState) -> str:
        return "rewrite_query" if state["retrieval_attempts"] < self.max_retrieval_attempts else "abstain"

    def after_rerank(self, state: RagState) -> str:
        """Relevance gate: weak evidence -> retry once, then abstain."""
        if state["hits"] and state["best_score"] >= self.min_score:
            return "check_evidence" if self.evidence_check else "generate"
        return self._retry_or_abstain(state)

    def after_evidence(self, state: RagState) -> str:
        return "generate" if state["evidence_sufficient"] else self._retry_or_abstain(state)

    def _regenerate_or_abstain(self, state: RagState) -> str:
        return "generate" if state["generation_attempts"] < self.max_generation_attempts else "abstain"

    def after_citations(self, state: RagState) -> str:
        if state["llm_output"].status == "insufficient_evidence":
            return "abstain"
        if state["claims"]:
            return "verify_claims" if self.claim_verification else "respond"
        return self._regenerate_or_abstain(state)

    def after_verification(self, state: RagState) -> str:
        return "respond" if not state["unsupported_claims"] else self._regenerate_or_abstain(state)


def _citation(source_id: str, hit: SearchHit, quote: str) -> Citation:
    return Citation(
        source_id=source_id, chunk_id=hit.chunk_id, document=hit.document, document_id=hit.document_id,
        page=hit.page, section=hit.section, quote=quote, effective_date=hit.effective_date, status=hit.status,
    )


def _valid_conflicts(output: LLMOutput, by_id: dict[str, SearchHit]) -> list[Conflict]:
    """Keep conflicts that point to at least two retrieved sources."""
    conflicts = []
    for conflict in output.conflicts:
        ids = list(dict.fromkeys(sid.strip() for sid in conflict.source_ids if sid.strip() in by_id))
        if len(ids) >= 2 and conflict.description.strip():
            conflicts.append(
                Conflict(
                    description=conflict.description.strip(),
                    sources=[
                        ConflictSource(
                            source_id=sid, document=by_id[sid].document, document_id=by_id[sid].document_id,
                            effective_date=by_id[sid].effective_date, status=by_id[sid].status,
                        )
                        for sid in ids
                    ],
                )
            )
    return conflicts
