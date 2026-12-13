"""The data that flows through the RAG workflow.

Each node reads some keys and returns a dict with the keys it changes;
LangGraph merges that into the state.
"""

from typing import TypedDict

from app.rag.schemas import Citation, LLMOutput, RagAnswer
from app.retrieval.vector_store import SearchHit
from app.security.access import AccessScope


class RagState(TypedDict, total=False):
    # Input
    question: str
    scope: AccessScope
    department: str | None          # optional metadata filter

    # Working data
    queries: list[str]              # search queries (original question + rewrites)
    retrieval_attempts: int
    candidates: list[list[SearchHit]]  # search results, one list per query
    hits: list[SearchHit]           # final evidence after reranking (best attempt so far)
    best_score: float               # evidence strength of `hits` (rerank score, or similarity)
    generation_attempts: int
    feedback: str                   # note to the LLM after a failed citation check
    llm_output: LLMOutput
    citations: list[Citation]
    abstain_reason: str

    # Output
    result: RagAnswer
    steps: list[str]                # names of the nodes that ran, in order
