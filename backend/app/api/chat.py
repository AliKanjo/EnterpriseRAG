"""Question answering route."""

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from app.config import get_settings
from app.dependencies import get_embedder, get_llm, get_reranker, get_vector_store
from app.ingestion.embeddings import Embedder
from app.llm.client import LLMClient, LLMError
from app.rag.pipeline import answer_question
from app.rag.schemas import RagAnswer
from app.retrieval.reranker import Reranker
from app.retrieval.vector_store import VectorStore
from app.security.access import AccessScope

router = APIRouter(prefix="/chat", tags=["chat"])


class AskRequest(BaseModel):
    question: str = Field(min_length=3, max_length=1000)
    department: str | None = Field(default=None, max_length=50)  # optional: search one department only


def get_access_scope(store: VectorStore = Depends(get_vector_store)) -> AccessScope:
    """Temporary until Phase 8 (login and document permissions in PostgreSQL).

    In development every indexed document is visible. In any other environment
    the route is closed, so it can never be deployed without real permissions.
    """
    if get_settings().environment != "development":
        raise HTTPException(status_code=403, detail="Document permissions are not configured.")
    return AccessScope.for_documents("dev-user", store.list_document_ids())


@router.post("/ask", response_model=RagAnswer)
def ask(
    request: AskRequest,
    scope: AccessScope = Depends(get_access_scope),
    embedder: Embedder = Depends(get_embedder),
    store: VectorStore = Depends(get_vector_store),
    llm: LLMClient = Depends(get_llm),
    reranker: Reranker | None = Depends(get_reranker),
) -> RagAnswer:
    settings = get_settings()
    try:
        return answer_question(
            request.question.strip(), scope, embedder=embedder, store=store, llm=llm, reranker=reranker,
            department=request.department, top_k=settings.retrieval_top_k,
            candidates=settings.retrieval_candidates, min_score=settings.min_retrieval_score,
            hybrid=settings.hybrid_search,
            query_rewriting=settings.query_rewriting, evidence_check=settings.evidence_check,
            claim_verification=settings.claim_verification,
        )
    except LLMError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
