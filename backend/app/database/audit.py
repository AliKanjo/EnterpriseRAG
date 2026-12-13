"""Audit trail for administrative and security-relevant actions."""

from sqlalchemy.orm import Session

from app.database.models import AuditLog


def audit(
    db: Session,
    action: str,
    *,
    actor_id: int | None,
    target_type: str | None = None,
    target_id: str | int | None = None,
    details: dict | None = None,
) -> None:
    """Add an audit entry to the current transaction (committed with the change it records)."""
    db.add(
        AuditLog(
            actor_id=actor_id,
            action=action,
            target_type=target_type,
            target_id=str(target_id) if target_id is not None else None,
            details=details,
        )
    )
