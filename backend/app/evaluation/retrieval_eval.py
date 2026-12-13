"""Retrieval evaluation: Recall@K, MRR and how well the score separates
answerable from unanswerable questions.

Run from the backend folder:
    python -m app.evaluation.retrieval_eval
"""

import json
from dataclasses import dataclass
from pathlib import Path

from app.ingestion.embeddings import Embedder, SentenceTransformerEmbedder
from app.ingestion.pipeline import ingest_file
from app.retrieval.indexing import index_document
from app.retrieval.vector_store import VectorStore, make_client
from app.security.access import AccessScope

ROOT = Path(__file__).resolve().parents[3]
DOCUMENTS = ROOT / "data" / "sample_documents"
QUESTIONS = ROOT / "data" / "eval" / "questions.jsonl"


@dataclass
class QuestionResult:
    id: str
    category: str
    rank: int | None  # 1-based position of the first relevant chunk, None if not in top K
    top_score: float


def load_questions(path: Path = QUESTIONS) -> list[dict]:
    return [json.loads(line) for line in path.read_text().splitlines() if line.strip()]


def build_store(embedder: Embedder) -> tuple[VectorStore, AccessScope]:
    store = VectorStore(make_client(":memory:"), "eval", embedder.dimension)
    store.ensure_collection()
    ids = []
    for number, path in enumerate(sorted(DOCUMENTS.glob("*.txt")), start=1):
        document_id = f"doc_{number:03d}"
        chunks = ingest_file(path, document=path.name, document_id=document_id, department="eval")
        index_document(chunks, embedder, store)
        ids.append(document_id)
    return store, AccessScope.for_documents("evaluator", ids)


def evaluate(embedder: Embedder, k: int = 5) -> list[QuestionResult]:
    store, scope = build_store(embedder)
    results = []
    for q in load_questions():
        hits = store.search(embedder.embed_query(q["question"]), scope, top_k=k)
        expected = {tuple(pair) for pair in q["expected"]}
        rank = next((i for i, h in enumerate(hits, 1) if (h.document, h.section) in expected), None)
        results.append(QuestionResult(q["id"], q["category"], rank, hits[0].score if hits else 0.0))
    return results


def summarise(results: list[QuestionResult], k: int = 5) -> dict:
    answerable = [r for r in results if r.category == "answerable"]
    unanswerable = [r for r in results if r.category == "unanswerable"]
    summary = {
        f"recall@1": sum(r.rank == 1 for r in answerable) / len(answerable),
        f"recall@{k}": sum(r.rank is not None for r in answerable) / len(answerable),
        "mrr": sum(1 / r.rank for r in answerable if r.rank) / len(answerable),
        "answerable_top_score_min": min(r.top_score for r in answerable),
        "unanswerable_top_score_max": max(r.top_score for r in unanswerable) if unanswerable else None,
    }
    # Pick the score threshold that classifies the most questions correctly
    # (answerable must be >= threshold, unanswerable must be below it).
    best = (0.0, -1)
    for t in sorted({r.top_score for r in results}):
        correct = sum(r.top_score >= t for r in answerable) + sum(r.top_score < t for r in unanswerable)
        if correct > best[1]:
            best = (t, correct)
    summary["best_threshold"] = best[0]
    summary["best_threshold_accuracy"] = best[1] / len(results)
    return summary


def main() -> None:
    results = evaluate(SentenceTransformerEmbedder())
    for r in results:
        print(f"{r.id} {r.category:<13} rank={r.rank} top_score={r.top_score:.3f}")
    print(json.dumps(summarise(results), indent=2))


if __name__ == "__main__":
    main()
