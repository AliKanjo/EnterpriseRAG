"""The answer evaluation command: saves each result, stops on a rate limit and resumes later."""

import json

import pytest

import app.config as config
import app.dependencies as dependencies
import app.ingestion.embeddings as embeddings
from app.evaluation import answer_eval
from app.llm.client import LLMRateLimited
from app.rag.prompts import EVIDENCE_PROMPT, REWRITE_PROMPT, VERIFY_PROMPT
from tests.conftest import FakeEmbedder


class ScriptedLLM:
    """Says the evidence is insufficient for every question, and runs out of quota after `budget` calls."""

    def __init__(self, budget):
        self.budget = budget

    def generate_json(self, system, user):
        if self.budget == 0:
            raise LLMRateLimited("limit", retry_after=600)
        self.budget -= 1
        if system == REWRITE_PROMPT:
            return {"queries": []}
        if system == EVIDENCE_PROMPT:
            return {"sufficient": False, "missing": "not in the sources"}
        if system == VERIFY_PROMPT:
            return {"results": []}
        return {"status": "insufficient_evidence", "explanation": "no"}


@pytest.fixture
def setup(monkeypatch, tmp_path):
    settings = config.get_settings().model_copy(update={"groq_api_key": "test", "groq_model": "test/model",
                                                       "query_rewriting": False, "min_retrieval_score": -1.0})
    monkeypatch.setattr(config, "get_settings", lambda: settings)
    monkeypatch.setattr(embeddings, "SentenceTransformerEmbedder", lambda *a, **k: FakeEmbedder())
    monkeypatch.setattr(dependencies, "get_reranker", lambda: None)
    monkeypatch.setattr(answer_eval, "RESULTS_DIR", tmp_path)
    llm = ScriptedLLM(budget=2)
    monkeypatch.setattr(dependencies, "get_llm", lambda: llm)
    return llm, tmp_path / "answers_test_model.jsonl"


def test_run_saves_progress_stops_on_rate_limit_and_resumes(setup, capsys):
    llm, results = setup
    ids = "q17,q18,q21"  # three unanswerable questions: refusing them passes
    answer_eval.main(["--ids", ids])
    assert "Stopped by the rate limit" in capsys.readouterr().out
    first = [json.loads(line) for line in results.read_text().splitlines()]
    assert 1 <= len(first) < 3 and all(r["passed"] for r in first)  # stopped part-way, nothing lost

    llm.budget = 100
    answer_eval.main(["--ids", ids])
    records = [json.loads(line) for line in results.read_text().splitlines()]
    assert [r["id"] for r in records] == ["q17", "q18", "q21"]  # earlier results were not redone
    summary = json.loads(results.with_suffix(".summary.json").read_text())
    assert summary["questions"] == 3 and summary["abstention_accuracy"] == 1.0
    assert not summary["complete"]  # the summary counts the whole set, and 98 questions never ran


def test_retry_failed_runs_only_failed_questions_again(setup):
    llm, results = setup
    llm.budget = 100
    failed = {"id": "q17", "category": "unanswerable", "passed": False, "problems": ["x"], "answered": True,
              "cited_expected": None, "forbidden_found": None, "conflict_reported": None,
              "question": "?", "status": "answered", "answer": "", "citations": [], "conflicts": [],
              "warnings": [], "steps": [], "seconds": 1.0}
    passed = {**failed, "id": "q18", "passed": True, "problems": []}
    results.write_text(json.dumps(failed) + "\n" + json.dumps(passed) + "\n")

    answer_eval.main(["--ids", "q17,q18", "--retry-failed"])
    lines = [json.loads(line) for line in results.read_text().splitlines()]
    assert [r["id"] for r in lines] == ["q17", "q18", "q17"]  # only q17 ran again
    summary = json.loads(results.with_suffix(".summary.json").read_text())
    assert summary["overall"] == 1.0  # the new q17 result replaced the old one


def test_report_shows_only_the_latest_result_of_each_question(setup, capsys, monkeypatch):
    from app.evaluation import report

    _, results = setup
    monkeypatch.setattr(report, "RESULTS_DIR", results.parent)
    base = {"category": "answerable", "problems": ["x"], "question": "?", "status": "answered", "answer": "",
            "citations": [], "conflicts": [], "steps": []}
    lines = [{**base, "id": "q1", "passed": False}, {**base, "id": "q2", "passed": True},
             {**base, "id": "q1", "passed": True}]
    results.write_text("".join(json.dumps(r) + "\n" for r in lines))
    report.main()
    assert "0 failed of 2" in capsys.readouterr().out


def test_rerun_repeats_a_group_and_keeps_the_totals_of_the_whole_set(setup):
    llm, results = setup
    llm.budget = 100
    answer_eval.main(["--ids", "q17,q18"])
    answer_eval.main(["--ids", "q17", "--rerun"])
    lines = [json.loads(line)["id"] for line in results.read_text().splitlines()]
    assert lines == ["q17", "q18", "q17"]
    summary = json.loads(results.with_suffix(".summary.json").read_text())
    assert summary["questions"] == 2  # q18 still counts although only q17 ran this time
