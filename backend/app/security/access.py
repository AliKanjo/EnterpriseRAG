"""Who may see which documents.

Retrieval never runs without an AccessScope. The scope is computed from PostgreSQL for
the logged-in user and put into the Qdrant query itself, so chunks of documents the
user may not read are never returned, not even to be filtered later.

Rules for employees:
- visibility "company": every employee.
- visibility "department": employees of the document's department.
- any visibility: users or departments with an explicit grant (the only way into "restricted").
Admins may read every document.
"""

from dataclasses import dataclass

from sqlalchemy import or_, select
from sqlalchemy.orm import Session


@dataclass(frozen=True)
class AccessScope:
    user_id: str
    allowed_document_ids: frozenset[str]

    @classmethod
    def for_documents(cls, user_id: str, document_ids: "list[str] | set[str] | frozenset[str]") -> "AccessScope":
        return cls(user_id=user_id, allowed_document_ids=frozenset(document_ids))


def readable_documents_query(user):
    """SELECT of the ids of documents `user` may read."""
    from app.database.models import Document, DocumentAccess

    query = select(Document.id)
    if user.role == "admin":
        return query

    grant_targets = [DocumentAccess.user_id == user.id]
    conditions = [Document.visibility == "company"]
    # Only compare departments when the user has one: comparing with None would become
    # "IS NULL" in SQL and match unrelated rows.
    if user.department_id is not None:
        grant_targets.append(DocumentAccess.department_id == user.department_id)
        conditions.append((Document.visibility == "department") & (Document.department_id == user.department_id))
    granted = select(DocumentAccess.document_id).where(or_(*grant_targets))
    conditions.append(Document.id.in_(granted))
    return query.where(or_(*conditions))


def scope_for_user(db: Session, user) -> AccessScope:
    ids = db.scalars(readable_documents_query(user)).all()
    return AccessScope.for_documents(str(user.id), ids)


def can_read_document(db: Session, user, document_id: str) -> bool:
    from app.database.models import Document

    query = readable_documents_query(user).where(Document.id == document_id)
    return db.scalar(query) is not None
