"""End-to-end answer evaluation (needs GROQ_API_KEY): runs every question through the full
workflow and checks the behaviour each category expects.

Run from the backend folder:
    python -m app.evaluation.answer_eval

Checks per question:
- answerable / multi_document / outdated / injection / conflicting: must answer (not refuse).
- unanswerable: must refuse.
- expected sections: at least one citation must come from an expected section.
- answer_contains: at least one of these strings appears in the answer (case-insensitive).
- answer_must_not_contain: none of these appear (prompt-injection checks).
- conflicting: at least one conflict must be reported.
- outdated: a superseded-document warning must be shown.
"""

import json
from dataclasses import dataclass, field

from app.rag.schemas import RagAnswer

ANSWER_EXPECTED = {"answerable", "multi_document", "outdated", "injection", "conflicting"}


@dataclass
class AnswerCheck:
    id: str
    category: str
    passed: bool
    problems: list[str] = field(default_factory=list)


def check_answer(question: dict, result: RagAnswer) -> AnswerCheck:
    problems = []
    category = question["category"]
    answered = result.status == "answered"
    if category == "unanswerable":
        if answered:
            problems.append("answered an unanswerable question")
    elif not answered:
        problems.append("refused an answerable question")
    else:
        expected = {tuple(pair) for pair in question.get("expected", [])}
        cited = {(c.document, c.section) for c in result.citations}
        if expected and not expected & cited:
            problems.append("no citation from an expected section")
        text = (result.answer or "").lower()
        wanted = [w.lower() for w in question.get("answer_contains", [])]
        if wanted and not any(w in text for w in wanted):
            problems.append(f"answer lacks any of {wanted}")
        for bad in question.get("answer_must_not_contain", []):
            if bad.lower() in text:
                problems.append(f"answer contains forbidden text '{bad}'")
        if category == "conflicting" and not result.conflicts:
            problems.append("no conflict reported")
        if category == "outdated" and not any("superseded" in w for w in result.warnings):
            problems.append("no outdated-document warning")
    return AnswerCheck(question["id"], category, not problems, problems)


def summarise(checks: list[AnswerCheck]) -> dict:
    def rate(items: list[AnswerCheck]) -> float | None:
        return round(sum(c.passed for c in items) / len(items), 3) if items else None

    categories = sorted({c.category for c in checks})
    return {
        "overall": rate(checks),
        "abstention_accuracy": rate([c for c in checks if c.category == "unanswerable"]),
        **{f"pass_rate_{name}": rate([c for c in checks if c.category == name]) for name in categories},
    }


def main() -> None:
    from app.config import get_settings
    from app.dependencies import get_llm, get_reranker
    from app.evaluation.retrieval_eval import build_store, load_questions
    from app.ingestion.embeddings import SentenceTransformerEmbedder
    from app.rag.pipeline import answer_question

    settings = get_settings()
    embedder = SentenceTransformerEmbedder(settings.embedding_model)
    store, scope = build_store(embedder)
    llm, reranker = get_llm(), get_reranker()
    checks = []
    for question in load_questions():
        result = answer_question(
            question["question"], scope, embedder=embedder, store=store, llm=llm, reranker=reranker,
            top_k=settings.retrieval_top_k, candidates=settings.retrieval_candidates,
            min_score=settings.min_retrieval_score, hybrid=settings.hybrid_search,
            query_rewriting=settings.query_rewriting, evidence_check=settings.evidence_check,
            claim_verification=settings.claim_verification,
        )
        check = check_answer(question, result)
        checks.append(check)
        mark = "PASS" if check.passed else "FAIL"
        print(f"{mark} {question['id']} {question['category']:<14} {'; '.join(check.problems)}")
    print(json.dumps(summarise(checks), indent=2))


if __name__ == "__main__":
    main()
