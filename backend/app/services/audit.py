import uuid
from typing import Any

from sqlalchemy.orm import Session

from app.models.enums import ActorType
from app.models.operations import AuditLog


def record_audit_log(
    db: Session,
    *,
    organization_id: uuid.UUID,
    action: str,
    entity_type: str,
    entity_id: str | uuid.UUID | None,
    actor_id: uuid.UUID | None = None,
    actor_type: ActorType = ActorType.USER,
    request_id: str | None = None,
    before_summary: dict[str, Any] | None = None,
    after_summary: dict[str, Any] | None = None,
) -> AuditLog:
    """Append an immutable audit log entry inside the caller's active transaction."""
    entry = AuditLog(
        organization_id=organization_id,
        actor_type=(
            ActorType.SYSTEM if actor_id is None and actor_type == ActorType.USER else actor_type
        ).value,
        actor_id=actor_id,
        action=action,
        entity_type=entity_type,
        entity_id=str(entity_id) if entity_id is not None else None,
        request_id=request_id,
        before_summary=before_summary,
        after_summary=after_summary,
    )
    db.add(entry)
    return entry
