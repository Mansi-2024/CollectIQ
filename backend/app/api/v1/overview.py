from datetime import datetime
from typing import Any
from uuid import UUID

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, ConfigDict
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import AuthContext, get_auth_context
from app.database.session import get_db
from app.models.operations import AuditLog
from app.modules.receivables.service import get_receivables_overview
from app.schemas.receivables import ReceivablesOverviewOut

router = APIRouter(tags=["overview"])


class AuditLogOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    actor_type: str
    actor_id: UUID | None
    action: str
    entity_type: str
    entity_id: str | None
    request_id: str | None
    before_summary: dict[str, Any] | None
    after_summary: dict[str, Any] | None
    created_at: datetime


@router.get("/overview", response_model=ReceivablesOverviewOut)
def get_overview(
    ctx: AuthContext = Depends(get_auth_context),
    db: Session = Depends(get_db),
) -> ReceivablesOverviewOut:
    return get_receivables_overview(
        db,
        organization_id=ctx.organization_id,
        timezone_name=ctx.organization.timezone,
    )


@router.get("/audit-logs", response_model=list[AuditLogOut])
def list_audit_logs(
    limit: int = Query(default=50, ge=1, le=200),
    ctx: AuthContext = Depends(get_auth_context),
    db: Session = Depends(get_db),
) -> list[AuditLogOut]:
    logs = (
        db.execute(
            select(AuditLog)
            .where(AuditLog.organization_id == ctx.organization_id)
            .order_by(AuditLog.created_at.desc())
            .limit(limit)
        )
        .scalars()
        .all()
    )
    return [AuditLogOut.model_validate(entry) for entry in logs]
