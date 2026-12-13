"""The data that flows through the RAG workflow.

Each node reads some keys and returns a dict with the keys it changes;
LangGraph merges that into the state.
"""

from typing import TypedDict

from app.rag.schemas import Claim, Conflict, LLMOutput, RagAnswer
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
    evidence_sufficient: bool       # verdict of the independent evidence check
    llm_output: LLMOutput
    claims: list[Claim]             # claims whose citations passed the quote check
    conflicts: list[Conflict]
    unsupported_claims: list[str]   # claims the verifier rejected
    abstain_reason: str

    # Output
    result: RagAnswer
    steps: list[str]                # names of the nodes that ran, in order
