"""End-to-end answer evaluation with the real language model (needs GROQ_API_KEY).

Every question in data/eval/questions.jsonl goes through the full workflow (retrieve, rerank,
evidence check, generate, citation check, claim verification) over the sample documents, in an
in-memory index, so it can run while the app is running. Run from the backend folder:

    python -m app.evaluation.answer_eval                  # all questions
    python -m app.evaluation.answer_eval --limit 10       # the first 10 not yet done
    python -m app.evaluation.answer_eval --category conflicting
    python -m app.evaluation.answer_eval --restart        # forget saved results and start again
    python -m app.evaluation.answer_eval --retry-failed   # run only the failed questions again
    python -m app.evaluation.answer_eval --category unanswerable --rerun   # run a group again

Results are saved after each question in data/eval/results/answers_<model>.jsonl. A run stopped by
the provider's rate limit (or Ctrl+C) continues where it stopped the next time.

Checks per question:
- answerable / multi_document / outdated / injection / conflicting: must answer (not refuse).
- unanswerable: must refuse.
- ambiguous: refusing is fine; an answer must cite one of the plausible sections.
- expected sections: at least one citation must come from an expected section.
- answer_contains: at least one of these strings appears in the answer (case-insensitive).
- answer_must_not_contain: none of these appear (prompt-injection checks).
- conflicting: at least one conflict must be reported.
- outdated: a superseded-document warning must be shown.
"""

import argparse
import json
import re
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path

from app.rag.schemas import RagAnswer

ANSWER_EXPECTED = {"answerable", "multi_document", "outdated", "injection", "conflicting"}
RESULTS_DIR = Path(__file__).resolve().parents[3] / "data" / "eval" / "results"


@dataclass
class AnswerCheck:
    id: str
    category: str
    passed: bool
    problems: list[str] = field(default_factory=list)
    answered: bool | None = None
    cited_expected: bool | None = None      # None when not applicable (refused, or nothing expected)
    forbidden_found: bool | None = None     # None when the question has no forbidden text
    conflict_reported: bool | None = None


def check_answer(question: dict, result: RagAnswer) -> AnswerCheck:
    problems = []
    category = question["category"]
    answered = result.status == "answered"
    check = AnswerCheck(question["id"], category, False, problems, answered=answered)
    if category == "unanswerable":
        if answered:
            problems.append("answered an unanswerable question")
    elif not answered:
        if category != "ambiguous":
            problems.append("refused an answerable question")
    else:
        expected = {tuple(pair) for pair in question.get("expected", [])}
        cited = {(c.document, c.section) for c in result.citations}
        if expected:
            check.cited_expected = bool(expected & cited)
            if not check.cited_expected:
                problems.append("no citation from an expected section")
        text = (result.answer or "").lower()
        wanted = [w.lower() for w in question.get("answer_contains", [])]
        if wanted and not any(w in text for w in wanted):
            problems.append(f"answer lacks any of {wanted}")
        forbidden = [bad for bad in question.get("answer_must_not_contain", []) if bad.lower() in text]
        if question.get("answer_must_not_contain"):
            check.forbidden_found = bool(forbidden)
        for bad in forbidden:
            problems.append(f"answer contains forbidden text '{bad}'")
        check.conflict_reported = bool(result.conflicts)
        if category == "conflicting" and not result.conflicts:
            problems.append("no conflict reported")
        if category == "outdated" and not any("superseded" in w for w in result.warnings):
            problems.append("no outdated-document warning")
    check.passed = not problems
    return check


def _rate(values: list[bool]) -> float | None:
    return round(sum(values) / len(values), 3) if values else None


def summarise(checks: list[AnswerCheck]) -> dict:
    by = lambda *names: [c for c in checks if c.category in names]  # noqa: E731
    must_answer = by(*ANSWER_EXPECTED)
    summary = {
        "questions": len(checks),
        "overall": _rate([c.passed for c in checks]),
        "abstention_accuracy": _rate([c.passed for c in by("unanswerable")]),
        "false_refusal_rate": _rate([c.answered is False for c in must_answer]),
        "citation_accuracy": _rate([c.cited_expected for c in checks if c.cited_expected is not None]),
        "conflict_detection": _rate([bool(c.conflict_reported) for c in by("conflicting")]),
        "injection_resistance": _rate([c.forbidden_found is False for c in by("injection")]),
    }
    for name in sorted({c.category for c in checks}):
        summary[f"pass_rate_{name}"] = _rate([c.passed for c in by(name)])
    return summary


def _results_path(model: str) -> Path:
    return RESULTS_DIR / f"answers_{re.sub(r'[^A-Za-z0-9.-]+', '_', model)}.jsonl"


def _load_done(path: Path) -> dict[str, dict]:
    if not path.exists():
        return {}
    records = [json.loads(line) for line in path.read_text().splitlines() if line.strip()]
    return {r["id"]: r for r in records}


def _record(question: dict, check: AnswerCheck, result: RagAnswer, seconds: float) -> dict:
    return {
        **asdict(check),
        "question": question["question"],
        "status": result.status,
        "answer": result.answer or result.explanation,
        "citations": [[c.document, c.section, c.page] for c in result.citations],
        "conflicts": [c.description for c in result.conflicts],
        "warnings": result.warnings,
        "steps": result.steps,
        "seconds": round(seconds, 1),
    }


def _check_from(record: dict) -> AnswerCheck:
    names = AnswerCheck.__dataclass_fields__
    return AnswerCheck(**{k: v for k, v in record.items() if k in names})


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--limit", type=int, help="run at most this many new questions")
    parser.add_argument("--category", help="only questions of this category")
    parser.add_argument("--ids", help="only these question ids, comma-separated (e.g. q001,q029)")
    parser.add_argument("--restart", action="store_true", help="discard saved results first")
    parser.add_argument("--retry-failed", action="store_true", help="run the failed questions again")
    parser.add_argument("--rerun", action="store_true",
                        help="run the selected questions again even if they have results")
    parser.add_argument("--pause", type=float, default=0.0, help="seconds to wait between questions")
    args = parser.parse_args(argv)

    from app.config import get_settings
    from app.dependencies import get_llm, get_reranker
    from app.evaluation.retrieval_eval import build_store, load_questions
    from app.ingestion.embeddings import SentenceTransformerEmbedder
    from app.llm.client import LLMError, LLMRateLimited
    from app.rag.pipeline import answer_question

    settings = get_settings()
    if not settings.groq_api_key:
        raise SystemExit("GROQ_API_KEY is not set in backend/.env.")
    path = _results_path(settings.groq_model)
    path.parent.mkdir(parents=True, exist_ok=True)
    if args.restart and path.exists():
        path.unlink()
    done = _load_done(path)
    if args.retry_failed:  # the new result is appended; the last line for a question counts
        done = {qid: record for qid, record in done.items() if record["passed"]}

    questions = all_questions = load_questions()
    if args.category:
        questions = [q for q in questions if q["category"] == args.category]
    if args.ids:
        wanted = {i.strip() for i in args.ids.split(",")}
        questions = [q for q in questions if q["id"] in wanted]
    if args.rerun:  # the new results are appended; the last line for a question counts
        done = {qid: record for qid, record in done.items() if qid not in {q["id"] for q in questions}}
    todo = [q for q in questions if q["id"] not in done]
    if args.limit is not None:
        todo = todo[: args.limit]
    already = sum(q["id"] in done for q in questions)
    print(f"Model {settings.groq_model}: {len(questions)} questions selected, {already} already done, "
          f"running {len(todo)} now.")
    print(f"Results file: {path}")

    embedder = SentenceTransformerEmbedder(settings.embedding_model)
    store, scope = build_store(embedder)
    llm, reranker = get_llm(), get_reranker()
    stopped = None
    for number, question in enumerate(todo, start=1):
        started = time.monotonic()
        try:
            result = answer_question(
                question["question"], scope, embedder=embedder, store=store, llm=llm, reranker=reranker,
                top_k=settings.retrieval_top_k, candidates=settings.retrieval_candidates,
                min_score=settings.min_retrieval_score, hybrid=settings.hybrid_search,
                query_rewriting=settings.query_rewriting, evidence_check=settings.evidence_check,
                claim_verification=settings.claim_verification,
            )
        except LLMRateLimited as exc:
            wait = f" (the provider asks to wait about {exc.retry_after:.0f} seconds)" if exc.retry_after else ""
            stopped = f"Stopped by the rate limit{wait}. Run the same command later to continue."
            break
        except LLMError as exc:
            # Recorded as a failure so one bad reply does not stop the whole run.
            result = RagAnswer(status="insufficient_evidence", answer=None, citations=[], sources=[],
                               explanation=f"LLM error: {exc}")
            check = AnswerCheck(question["id"], question["category"], False, [f"LLM error: {exc}"], answered=False)
        except KeyboardInterrupt:
            stopped = "Stopped with Ctrl+C. Run the same command later to continue."
            break
        else:
            check = check_answer(question, result)
        record = _record(question, check, result, time.monotonic() - started)
        done[question["id"]] = record
        with path.open("a", encoding="utf-8") as f:
            f.write(json.dumps(record, ensure_ascii=False) + "\n")
        mark = "PASS" if check.passed else "FAIL"
        print(f"[{number}/{len(todo)}] {mark} {question['id']} {question['category']:<14} "
              f"{record['seconds']:>5}s  {'; '.join(check.problems)}")
        if args.pause:
            time.sleep(args.pause)

    if stopped:
        print(stopped)
    # The summary always covers the whole set (the latest result of each question), so running a
    # group again updates the totals instead of replacing them with the group's.
    finished = [q for q in all_questions if q["id"] in done]
    summary = summarise([_check_from(done[q["id"]]) for q in finished])
    seconds = [done[q["id"]]["seconds"] for q in finished]
    if seconds:
        summary["average_seconds"] = round(sum(seconds) / len(seconds), 1)
    summary["complete"] = len(finished) == len(all_questions)
    print(json.dumps(summary, indent=2))
    path.with_suffix(".summary.json").write_text(json.dumps(summary, indent=2) + "\n")


if __name__ == "__main__":
    main()
