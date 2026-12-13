"""Dashboard numbers and the audit log (administrators only)."""

from fastapi import APIRouter, Depends, Query
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.api.schemas import AuditLogOut
from app.database.models import AuditLog, Document, Feedback, Message, User
from app.database.session import get_db
from app.dependencies import require_admin

router = APIRouter(prefix="/admin", tags=["admin"])


@router.get("/stats")
def stats(db: Session = Depends(get_db), _: User = Depends(require_admin)) -> dict:
    def count(query) -> int:
        return db.scalar(query) or 0

    by_status = dict(db.execute(select(Document.processing_status, func.count()).group_by(Document.processing_status)).all())
    answers = list(db.scalars(select(Message.answer).where(Message.role == "assistant")))
    refused = sum(1 for a in answers if a and a.get("status") == "insufficient_evidence")
    return {
        "documents": {"total": sum(by_status.values()), **{s: by_status.get(s, 0) for s in
                                                            ("queued", "processing", "indexed", "failed")}},
        "users": {
            "total": count(select(func.count()).select_from(User)),
            "active": count(select(func.count()).select_from(User).where(User.is_active.is_(True))),
        },
        "questions": {"total": len(answers), "refused": refused, "answered": len(answers) - refused},
        "feedback": {
            "positive": count(select(func.count()).select_from(Feedback).where(Feedback.rating == 1)),
            "negative": count(select(func.count()).select_from(Feedback).where(Feedback.rating == -1)),
        },
    }


@router.get("/audit-logs", response_model=list[AuditLogOut])
def audit_logs(
    limit: int = Query(default=50, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    action: str | None = Query(default=None, max_length=50),
    db: Session = Depends(get_db),
    _: User = Depends(require_admin),
) -> list[AuditLogOut]:
    query = (
        select(AuditLog, User.email)
        .outerjoin(User, User.id == AuditLog.actor_id)
        .order_by(AuditLog.id.desc())
        .limit(limit)
        .offset(offset)
    )
    if action:
        query = query.where(AuditLog.action == action)
    return [
        AuditLogOut.model_validate(log).model_copy(update={"actor_email": email})
        for log, email in db.execute(query)
    ]
