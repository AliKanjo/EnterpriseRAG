"""Entry point for answering a question. The steps live in nodes.py, the wiring in graph.py."""

from app.ingestion.embeddings import Embedder
from app.llm.client import LLMClient
from app.rag.citations import quote_in_source  # noqa: F401  (re-exported for callers and tests)
from app.rag.graph import build_graph
from app.rag.nodes import NO_EVIDENCE, RagNodes  # noqa: F401
from app.rag.schemas import RagAnswer
from app.retrieval.reranker import Reranker
from app.retrieval.vector_store import VectorStore
from app.security.access import AccessScope


def answer_question(
    question: str,
    scope: AccessScope,
    *,
    embedder: Embedder,
    store: VectorStore,
    llm: LLMClient,
    reranker: Reranker | None = None,
    department: str | None = None,
    top_k: int = 5,
    candidates: int = 20,
    min_score: float = 0.55,
    hybrid: bool = True,
    query_rewriting: bool = False,
    evidence_check: bool = False,
    claim_verification: bool = False,
) -> RagAnswer:
    nodes = RagNodes(
        embedder, store, llm, reranker=reranker, top_k=top_k, candidates=candidates, min_score=min_score,
        hybrid=hybrid, query_rewriting=query_rewriting, evidence_check=evidence_check,
        claim_verification=claim_verification,
    )
    final_state = build_graph(nodes).invoke(
        {"question": question, "scope": scope, "department": department, "steps": []}
    )
    return final_state["result"]
