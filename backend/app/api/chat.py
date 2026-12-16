"""Questions, conversation history and feedback. Every user sees only their own conversations."""

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.schemas import AskRequest, ChatResponse, ConversationDetail, ConversationOut, FeedbackIn
from app.config import get_settings
from app.database.models import Conversation, Feedback, Message, User
from app.database.session import get_db
from app.dependencies import get_current_user, get_embedder, get_llm, get_reranker, get_vector_store
from app.ingestion.embeddings import Embedder
from app.llm.client import LLMClient, LLMError, LLMRateLimited
from app.rag.pipeline import answer_question
from app.retrieval.reranker import Reranker
from app.retrieval.vector_store import VectorStore
from app.security.access import scope_for_user
from app.security.rate_limit import question_limiter

router = APIRouter(prefix="/chat", tags=["chat"])


def _own_conversation(db: Session, user: User, conversation_id: str) -> Conversation:
    conversation = db.get(Conversation, conversation_id)
    if conversation is None or conversation.user_id != user.id:
        raise HTTPException(status_code=404, detail="Conversation not found.")
    return conversation


@router.post("/ask", response_model=ChatResponse)
def ask(
    request: AskRequest,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
    embedder: Embedder = Depends(get_embedder),
    store: VectorStore = Depends(get_vector_store),
    llm: LLMClient = Depends(get_llm),
    reranker: Reranker | None = Depends(get_reranker),
) -> ChatResponse:
    settings = get_settings()
    if settings.questions_per_hour and question_limiter.count(str(user.id)) >= settings.questions_per_hour:
        raise HTTPException(
            status_code=429,
            detail=f"You can ask {settings.questions_per_hour} questions per hour. Try again later.",
        )
    question_limiter.record_failure(str(user.id))
    question = request.question.strip()
    conversation = (
        _own_conversation(db, user, request.conversation_id)
        if request.conversation_id
        else Conversation(user_id=user.id, title=question[:80])
    )
    # The user's permissions decide what can be searched; computed fresh for every question.
    scope = scope_for_user(db, user)
    try:
        answer = answer_question(
            question, scope, embedder=embedder, store=store, llm=llm, reranker=reranker,
            department=request.department, top_k=settings.retrieval_top_k,
            candidates=settings.retrieval_candidates, min_score=settings.min_retrieval_score,
            hybrid=settings.hybrid_search, query_rewriting=settings.query_rewriting,
            evidence_check=settings.evidence_check, claim_verification=settings.claim_verification,
        )
    except LLMRateLimited as exc:
        raise HTTPException(status_code=429, detail=str(exc)) from exc
    except LLMError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc

    db.add(conversation)
    db.flush()
    db.add(Message(conversation_id=conversation.id, role="user", content=question))
    reply = Message(
        conversation_id=conversation.id, role="assistant",
        content=answer.answer or answer.explanation or "", answer=answer.model_dump(mode="json"),
    )
    db.add(reply)
    db.commit()
    return ChatResponse(conversation_id=conversation.id, message_id=reply.id, answer=answer)


@router.get("/conversations", response_model=list[ConversationOut])
def list_conversations(db: Session = Depends(get_db), user: User = Depends(get_current_user)) -> list[Conversation]:
    query = select(Conversation).where(Conversation.user_id == user.id).order_by(Conversation.updated_at.desc())
    return list(db.scalars(query))


@router.get("/conversations/{conversation_id}", response_model=ConversationDetail)
def get_conversation(
    conversation_id: str, db: Session = Depends(get_db), user: User = Depends(get_current_user)
) -> Conversation:
    return _own_conversation(db, user, conversation_id)


@router.delete("/conversations/{conversation_id}", status_code=204)
def delete_conversation(
    conversation_id: str, db: Session = Depends(get_db), user: User = Depends(get_current_user)
) -> None:
    db.delete(_own_conversation(db, user, conversation_id))
    db.commit()


@router.post("/messages/{message_id}/feedback", status_code=204)
def give_feedback(
    message_id: int, body: FeedbackIn, db: Session = Depends(get_db), user: User = Depends(get_current_user)
) -> None:
    """Thumbs up (1) or down (-1) on one of your own assistant answers. Sending again replaces it."""
    message = db.get(Message, message_id)
    if message is None or message.role != "assistant":
        raise HTTPException(status_code=404, detail="Message not found.")
    _own_conversation(db, user, message.conversation_id)
    feedback = db.scalar(select(Feedback).where(Feedback.message_id == message_id, Feedback.user_id == user.id))
    if feedback is None:
        feedback = Feedback(message_id=message_id, user_id=user.id, rating=body.rating)
        db.add(feedback)
    feedback.rating, feedback.comment = body.rating, body.comment
    db.commit()
