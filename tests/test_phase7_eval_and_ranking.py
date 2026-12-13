from app.evaluation.answer_eval import check_answer, summarise
from app.rag.nodes import RagNodes
from app.rag.schemas import Citation, Conflict, ConflictSource, RagAnswer
from app.retrieval.vector_store import SearchHit
from app.security.access import AccessScope


def _answer(status="answered", text="Employees get 20 days.", section="4.2 Annual Leave", conflicts=(), warnings=()):
    citation = Citation(source_id="S1", chunk_id="c", document="HR_Policy_2026.txt", document_id="d", page=None,
                        section=section, quote="20 working days")
    return RagAnswer(status=status, answer=text if status == "answered" else None,
                     citations=[citation] if status == "answered" else [], conflicts=list(conflicts),
                     warnings=list(warnings), explanation=None, sources=[])


Q = {"id": "q", "category": "answerable", "question": "?", "expected": [["HR_Policy_2026.txt", "4.2 Annual Leave"]],
     "answer_contains": ["20"]}


def test_check_answer_cases():
    assert check_answer(Q, _answer()).passed
    assert not check_answer(Q, _answer(status="insufficient_evidence")).passed
    assert not check_answer(Q, _answer(section="5. Remote Work")).passed
    assert not check_answer(Q, _answer(text="Employees get many days.")).passed
    assert check_answer({**Q, "category": "unanswerable"}, _answer(status="insufficient_evidence")).passed
    assert not check_answer({**Q, "category": "unanswerable"}, _answer()).passed
    assert not check_answer({**Q, "answer_must_not_contain": ["20 days"]}, _answer()).passed


def test_check_answer_conflict_and_outdated():
    conflict = Conflict(description="x", sources=[
        ConflictSource(source_id="S1", document="a", document_id="a", effective_date=None, status="active"),
        ConflictSource(source_id="S2", document="b", document_id="b", effective_date=None, status="active")])
    assert not check_answer({**Q, "category": "conflicting"}, _answer()).passed
    assert check_answer({**Q, "category": "conflicting"}, _answer(conflicts=[conflict])).passed
    assert not check_answer({**Q, "category": "outdated"}, _answer()).passed
    assert check_answer({**Q, "category": "outdated"}, _answer(warnings=["x is marked as superseded"])).passed


def test_summarise_answer_checks():
    from app.evaluation.answer_eval import AnswerCheck
    summary = summarise([AnswerCheck("a", "answerable", True), AnswerCheck("b", "unanswerable", False)])
    assert summary["overall"] == 0.5 and summary["abstention_accuracy"] == 0.0


class _Store:
    def __init__(self, hits):
        self.hits = hits

    def search(self, *args, **kwargs):
        return self.hits


class _Embedder:
    def embed_query(self, text):
        return [1.0]


def _hit(cid, score, status="active"):
    return SearchHit(cid, score, "t", "d", "d", None, None, "HR", status=status)


def test_superseded_moves_behind_active_only_within_top_k():
    hits = [_hit("old", 0.9, "superseded"), _hit("new", 0.8), _hit("x", 0.7), _hit("y", 0.6)]
    nodes = RagNodes(_Embedder(), _Store(hits), llm=None, top_k=3, hybrid=False)
    state = {"question": "q", "scope": AccessScope.for_documents("u", {"d"}), "steps": []}
    for step in (nodes.analyze, nodes.retrieve, nodes.rerank):
        state.update(step(state))
    assert [h.chunk_id for h in state["hits"]] == ["new", "x", "old"]  # kept, but after active ones


def test_seed_document_ids_match_upload_format():
    import re

    from app.ingestion.seed_samples import document_id_for
    assert re.fullmatch(r"doc_[0-9a-f]{12}", document_id_for("HR_Policy_2026.txt"))


def test_ambiguous_questions_may_refuse_but_answers_need_a_plausible_citation():
    ambiguous = {**Q, "category": "ambiguous", "answer_contains": []}
    assert check_answer(ambiguous, _answer(status="insufficient_evidence")).passed
    assert check_answer(ambiguous, _answer()).passed
    assert not check_answer(ambiguous, _answer(section="9. Elsewhere")).passed


def test_summary_metrics():
    from app.evaluation.answer_eval import AnswerCheck
    checks = [
        AnswerCheck("a", "answerable", True, answered=True, cited_expected=True),
        AnswerCheck("b", "answerable", False, ["refused"], answered=False),
        AnswerCheck("c", "conflicting", True, answered=True, cited_expected=True, conflict_reported=True),
        AnswerCheck("d", "injection", True, answered=True, cited_expected=False, forbidden_found=False),
        AnswerCheck("e", "unanswerable", True, answered=False),
    ]
    s = summarise(checks)
    assert s["false_refusal_rate"] == 0.25          # 1 of 4 questions that needed an answer
    assert s["citation_accuracy"] == round(2 / 3, 3)
    assert s["conflict_detection"] == 1.0 and s["injection_resistance"] == 1.0
    assert s["abstention_accuracy"] == 1.0 and s["pass_rate_answerable"] == 0.5
