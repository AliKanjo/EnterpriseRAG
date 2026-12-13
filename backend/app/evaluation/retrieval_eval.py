"""Retrieval evaluation.

Runs the same retrieve + rerank steps the app uses (without the LLM) and reports:
- Recall@1: the first result is relevant.
- Recall@K: share of the expected sections found in the top K (averaged).
- Full recall@K: all expected sections found (matters for multi-document questions).
- MRR: 1 / position of the first relevant result, averaged.
- How well the evidence score separates answerable from unanswerable questions.

Run from the backend folder:
    python -m app.evaluation.retrieval_eval
"""

import json
from dataclasses import dataclass
from pathlib import Path

from app.ingestion.embeddings import Embedder, SentenceTransformerEmbedder
from app.ingestion.pipeline import ingest_file
from app.ingestion.seed_samples import sample_files
from app.rag.nodes import RagNodes
from app.retrieval.indexing import index_document
from app.retrieval.reranker import Reranker
from app.retrieval.vector_store import VectorStore, make_client
from app.security.access import AccessScope

ROOT = Path(__file__).resolve().parents[3]
DOCUMENTS = ROOT / "data" / "sample_documents"
METADATA = DOCUMENTS / "metadata.json"
QUESTIONS = ROOT / "data" / "eval" / "questions.jsonl"


@dataclass
class QuestionResult:
    id: str
    category: str
    rank: int | None        # 1-based position of the first relevant chunk, None if not in top K
    found: int              # how many expected sections appear in the top K
    expected: int           # how many expected sections the question has
    evidence: float         # evidence score the pipeline would use for its decision


def load_questions(path: Path = QUESTIONS) -> list[dict]:
    return [json.loads(line) for line in path.read_text().splitlines() if line.strip()]


def build_store(embedder: Embedder) -> tuple[VectorStore, AccessScope]:
    store = VectorStore(make_client(":memory:"), "eval", embedder.dimension)
    store.ensure_collection()
    ids = []
    metadata = json.loads(METADATA.read_text()) if METADATA.exists() else {}
    for number, path in enumerate(sample_files(), start=1):
        document_id = f"doc_{number:03d}"
        info = metadata.get(path.name, {})
        chunks = ingest_file(
            path, document=path.name, document_id=document_id, department=info.get("department", "eval"),
            effective_date=info.get("effective_date"), status=info.get("status", "active"),
        )
        index_document(chunks, embedder, store)
        ids.append(document_id)
    return store, AccessScope.for_documents("evaluator", ids)


def evaluate(
    embedder: Embedder,
    *,
    reranker: Reranker | None = None,
    hybrid: bool = False,
    k: int = 5,
    store_and_scope: tuple[VectorStore, AccessScope] | None = None,
) -> list[QuestionResult]:
    store, scope = store_and_scope or build_store(embedder)
    nodes = RagNodes(embedder, store, llm=None, reranker=reranker, top_k=k, hybrid=hybrid)
    results = []
    for q in load_questions():
        state: dict = {"question": q["question"], "scope": scope, "steps": []}
        state.update(nodes.analyze(state))
        state.update(nodes.retrieve(state))
        state.update(nodes.rerank(state))
        hits = state["hits"]
        expected = {tuple(pair) for pair in q["expected"]}
        keys = [(h.document, h.section) for h in hits]
        rank = next((i for i, key in enumerate(keys, 1) if key in expected), None)
        # An ambiguous question lists every plausible section; finding any one of them is enough.
        needed = 1 if q["category"] == "ambiguous" else len(expected)
        found = min(len(expected & set(keys)), needed)
        results.append(QuestionResult(q["id"], q["category"], rank, found, needed, state["best_score"]))
    return results


def summarise(results: list[QuestionResult], k: int = 5) -> dict:
    answerable = [r for r in results if r.category != "unanswerable"]
    unanswerable = [r for r in results if r.category == "unanswerable"]
    summary = {
        "questions": len(results),
        "recall@1": sum(r.rank == 1 for r in answerable) / len(answerable),
        f"recall@{k}": sum(r.found / r.expected for r in answerable) / len(answerable),
        f"full_recall@{k}": sum(r.found == r.expected for r in answerable) / len(answerable),
        "mrr": sum(1 / r.rank for r in answerable if r.rank) / len(answerable),
        "answerable_evidence_min": min(r.evidence for r in answerable),
        "unanswerable_evidence_max": max(r.evidence for r in unanswerable) if unanswerable else None,
    }
    # Threshold that classifies the most questions correctly (answerable >= t > unanswerable).
    best = (0.0, -1)
    for t in sorted({r.evidence for r in results}):
        correct = sum(r.evidence >= t for r in answerable) + sum(r.evidence < t for r in unanswerable)
        if correct > best[1]:
            best = (t, correct)
    summary["best_threshold"] = best[0]
    summary["best_threshold_accuracy"] = best[1] / len(results)
    return summary


def main() -> None:
    from app.config import get_settings
    from app.retrieval.reranker import CrossEncoderReranker

    embedder = SentenceTransformerEmbedder()
    store_and_scope = build_store(embedder)
    reranker = CrossEncoderReranker(get_settings().reranker_model)
    configs = {
        "semantic": dict(hybrid=False, reranker=None),
        "hybrid": dict(hybrid=True, reranker=None),
        "hybrid+rerank": dict(hybrid=True, reranker=reranker),
    }
    for name, options in configs.items():
        results = evaluate(embedder, store_and_scope=store_and_scope, **options)
        print(f"\n=== {name} ===")
        for r in results:
            print(f"{r.id} {r.category:<14} rank={r.rank} found={r.found}/{r.expected} evidence={r.evidence:.3f}")
        print(json.dumps({key: round(v, 3) if isinstance(v, float) else v for key, v in summarise(results).items()}))


if __name__ == "__main__":
    main()
