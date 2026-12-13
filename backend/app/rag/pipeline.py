"""Entry point for answering a question. The steps live in nodes.py, the wiring in graph.py."""

from app.ingestion.embeddings import Embedder
from app.llm.client import LLMClient
from app.rag.citations import quote_in_source  # noqa: F401  (re-exported for callers and tests)
from app.rag.graph import build_graph
from app.rag.nodes import NO_EVIDENCE, RagNodes  # noqa: F401
from app.rag.schemas import RagAnswer
from app.retrieval.vector_store import VectorStore
from app.security.access import AccessScope


def answer_question(
    question: str,
    scope: AccessScope,
    *,
    embedder: Embedder,
    store: VectorStore,
    llm: LLMClient,
    top_k: int = 5,
    min_score: float = 0.55,
) -> RagAnswer:
    nodes = RagNodes(embedder, store, llm, top_k=top_k, min_score=min_score)
    final_state = build_graph(nodes).invoke({"question": question, "scope": scope, "steps": []})
    return final_state["result"]
