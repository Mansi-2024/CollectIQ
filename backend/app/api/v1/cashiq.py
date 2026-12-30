from datetime import date
from decimal import Decimal
from typing import Any
from uuid import UUID

from fastapi import APIRouter, Depends, Query, status
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.api.deps import AuthContext, get_auth_context, require_roles
from app.database.session import get_db
from app.models.enums import MembershipRole
from app.models.intelligence import CashflowObligation
from app.modules.cashiq.service import (
    compute_cashflow_forecast,
    create_obligation,
    delete_obligation,
    list_obligations,
    update_obligation,
)

router = APIRouter(prefix="/cashiq", tags=["cashiq"])

WRITE_ROLES = (MembershipRole.OWNER, MembershipRole.ADMIN, MembershipRole.FINANCE)


class ObligationCreate(BaseModel):
    name: str = Field(min_length=2, max_length=160)
    category: str = Field(default="other", max_length=48)
    amount: Decimal = Field(gt=Decimal("0"))
    due_date: date
    recurrence: str = Field(default="one_time", max_length=24)
    status: str = Field(default="planned", max_length=24)
    notes: str | None = Field(default=None, max_length=1000)


class ObligationUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=2, max_length=160)
    category: str | None = Field(default=None, max_length=48)
    amount: Decimal | None = Field(default=None, gt=Decimal("0"))
    due_date: date | None = None
    recurrence: str | None = Field(default=None, max_length=24)
    status: str | None = Field(default=None, max_length=24)
    notes: str | None = Field(default=None, max_length=1000)


def _serialize_obligation(o: CashflowObligation) -> dict[str, Any]:
    return {
        "id": str(o.id),
        "organization_id": str(o.organization_id),
        "name": o.name,
        "category": o.category,
        "amount": f"{o.amount:.2f}",
        "currency": o.currency,
        "due_date": o.due_date.isoformat(),
        "recurrence": o.recurrence,
        "status": o.status,
        "notes": o.notes,
        "created_at": o.created_at.isoformat(),
        "updated_at": o.updated_at.isoformat(),
    }


@router.get("/forecast")
def get_forecast_route(
    horizon_weeks: int = Query(default=12, ge=4, le=26),
    scenario: str = Query(default="expected"),
    opening_cash: Decimal | None = Query(default=None),
    minimum_cash_buffer: Decimal = Query(default=Decimal("0.00"), ge=0),
    ctx: AuthContext = Depends(get_auth_context),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    resolved_opening = (
        opening_cash if opening_cash is not None else ctx.organization.available_cash
    )
    return compute_cashflow_forecast(
        db,
        organization_id=ctx.organization_id,
        horizon_weeks=horizon_weeks,
        scenario=scenario,
        opening_cash=resolved_opening,
        minimum_cash_buffer=minimum_cash_buffer,
        timezone_name=ctx.organization.timezone,
    )


@router.get("/obligations")
def list_obligations_route(
    ctx: AuthContext = Depends(get_auth_context),
    db: Session = Depends(get_db),
) -> list[dict[str, Any]]:
    return [
        _serialize_obligation(o) for o in list_obligations(db, organization_id=ctx.organization_id)
    ]


@router.post("/obligations", status_code=status.HTTP_201_CREATED)
def create_obligation_route(
    payload: ObligationCreate,
    ctx: AuthContext = Depends(require_roles(*WRITE_ROLES)),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    item = create_obligation(
        db,
        organization_id=ctx.organization_id,
        actor_id=ctx.user_id,
        name=payload.name,
        category=payload.category,
        amount=payload.amount,
        due_date=payload.due_date,
        recurrence=payload.recurrence,
        status=payload.status,
        notes=payload.notes,
        request_id=ctx.request_id,
    )
    return _serialize_obligation(item)


@router.patch("/obligations/{obligation_id}")
def update_obligation_route(
    obligation_id: UUID,
    payload: ObligationUpdate,
    ctx: AuthContext = Depends(require_roles(*WRITE_ROLES)),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    item = update_obligation(
        db,
        organization_id=ctx.organization_id,
        actor_id=ctx.user_id,
        obligation_id=obligation_id,
        updates=payload.model_dump(exclude_unset=True),
        request_id=ctx.request_id,
    )
    return _serialize_obligation(item)


@router.delete("/obligations/{obligation_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_obligation_route(
    obligation_id: UUID,
    ctx: AuthContext = Depends(require_roles(*WRITE_ROLES)),
    db: Session = Depends(get_db),
) -> None:
    delete_obligation(
        db,
        organization_id=ctx.organization_id,
        actor_id=ctx.user_id,
        obligation_id=obligation_id,
        request_id=ctx.request_id,
    )
