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

    # Working data
    query: str                      # text sent to the vector search (may be rewritten on retry)
    retrieval_attempts: int
    hits: list[SearchHit]
    best_score: float
    generation_attempts: int
    feedback: str                   # note to the LLM after a failed citation check
    llm_output: LLMOutput
    citations: list[Citation]
    abstain_reason: str

    # Output
    result: RagAnswer
    steps: list[str]                # names of the nodes that ran, in order
