"""REST API routes for Check Before Selling (`/api/v1/order-assessments/*`)."""

from __future__ import annotations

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
from app.modules.orders.service import (
    calculate_required_advance,
    cancel_order_assessment,
    draft_payment_terms_message,
    evaluate_order_assessment,
    get_order_assessment_detail,
    list_order_assessments,
    save_order_assessment,
    simulate_order_cashflow,
)

router = APIRouter(prefix="/order-assessments", tags=["check_before_selling"])

WRITE_ROLES = (MembershipRole.OWNER, MembershipRole.ADMIN, MembershipRole.FINANCE)


class OrderAssessmentInput(BaseModel):
    customer_id: UUID | None = None
    proposed_order_amount: Decimal = Field(gt=Decimal("0"))
    proposed_payment_terms_days: int = Field(default=30, ge=0, le=365)
    expected_delivery_date: date
    advance_amount: Decimal | None = Field(default=None, ge=Decimal("0"))
    advance_pct: Decimal | None = Field(default=None, ge=Decimal("0"), le=Decimal("100"))
    expected_invoice_date: date | None = None
    order_reference: str | None = Field(default=None, max_length=80)
    estimated_fulfilment_cost: Decimal | None = Field(default=None, ge=Decimal("0"))
    fulfilment_cost_date: date | None = None
    transportation_cost: Decimal | None = Field(default=None, ge=Decimal("0"))
    exposure_limit_amount: Decimal | None = Field(default=None, ge=Decimal("0"))
    minimum_cash_buffer: Decimal | None = Field(default=None, ge=Decimal("0"))
    notes: str | None = Field(default=None, max_length=1000)


class RequiredAdvanceInput(BaseModel):
    current_outstanding: Decimal = Field(ge=Decimal("0"))
    proposed_order_amount: Decimal = Field(gt=Decimal("0"))
    exposure_limit: Decimal = Field(ge=Decimal("0"))


class SimulateOrderCashflowInput(OrderAssessmentInput):
    payment_delay_days: int = Field(default=0, ge=0, le=180)
    horizon_weeks: int = Field(default=12, ge=4, le=26)


class DraftTermsMessageInput(BaseModel):
    customer_name: str = Field(min_length=1, max_length=200)
    order_amount: Decimal = Field(gt=Decimal("0"))
    advance_pct: Decimal = Field(default=Decimal("0"), ge=Decimal("0"), le=Decimal("100"))
    payment_terms_days: int = Field(default=30, ge=0, le=365)
    language: str = Field(default="english", max_length=24)


@router.post("/preview")
def preview_order_assessment_route(
    payload: OrderAssessmentInput,
    ctx: AuthContext = Depends(get_auth_context),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    return evaluate_order_assessment(
        db,
        organization_id=ctx.organization_id,
        timezone_name=ctx.organization.timezone,
        **payload.model_dump(),
    )


@router.post("/compare")
def compare_order_terms_route(
    payload: OrderAssessmentInput,
    ctx: AuthContext = Depends(get_auth_context),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    res = evaluate_order_assessment(
        db,
        organization_id=ctx.organization_id,
        timezone_name=ctx.organization.timezone,
        **payload.model_dump(),
    )
    return {
        "customer_name": res["customer_name"],
        "current_outstanding": res["current_outstanding"],
        "proposed_order_amount": res["proposed_order_amount"],
        "exposure_limit_amount": res["exposure_limit_amount"],
        "scenarios": res["scenarios"],
    }


@router.post("/required-advance")
def required_advance_route(
    payload: RequiredAdvanceInput,
    _ctx: AuthContext = Depends(get_auth_context),
) -> dict[str, Any]:
    return calculate_required_advance(**payload.model_dump())


@router.post("/simulate-cashflow")
def simulate_order_cashflow_route(
    payload: SimulateOrderCashflowInput,
    ctx: AuthContext = Depends(get_auth_context),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    return simulate_order_cashflow(
        db,
        organization_id=ctx.organization_id,
        proposed_order_amount=payload.proposed_order_amount,
        proposed_payment_terms_days=payload.proposed_payment_terms_days,
        expected_delivery_date=payload.expected_delivery_date,
        advance_amount=payload.advance_amount,
        advance_pct=payload.advance_pct,
        expected_invoice_date=payload.expected_invoice_date,
        estimated_fulfilment_cost=payload.estimated_fulfilment_cost,
        fulfilment_cost_date=payload.fulfilment_cost_date,
        transportation_cost=payload.transportation_cost,
        payment_delay_days=payload.payment_delay_days,
        horizon_weeks=payload.horizon_weeks,
        minimum_cash_buffer=payload.minimum_cash_buffer or Decimal("0.00"),
        timezone_name=ctx.organization.timezone,
    )


@router.post("/draft-message")
def draft_terms_message_route(
    payload: DraftTermsMessageInput,
    _ctx: AuthContext = Depends(require_roles(*WRITE_ROLES)),
) -> dict[str, Any]:
    return draft_payment_terms_message(**payload.model_dump())


@router.post("", status_code=status.HTTP_201_CREATED)
def save_order_assessment_route(
    payload: OrderAssessmentInput,
    ctx: AuthContext = Depends(require_roles(*WRITE_ROLES)),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    rec = save_order_assessment(
        db,
        organization_id=ctx.organization_id,
        actor_id=ctx.user_id,
        payload={**payload.model_dump(), "timezone_name": ctx.organization.timezone},
        request_id=ctx.request_id,
    )
    return {
        "id": str(rec.id),
        "status": rec.status,
        "combined_exposure": f"{rec.combined_exposure:.2f}",
        "assessment_category": rec.assessment_category,
    }


@router.get("")
def list_order_assessments_route(
    limit: int = Query(default=25, ge=1, le=100),
    ctx: AuthContext = Depends(get_auth_context),
    db: Session = Depends(get_db),
) -> list[dict[str, Any]]:
    return list_order_assessments(db, organization_id=ctx.organization_id, limit=limit)


@router.get("/{assessment_id}")
def get_order_assessment_route(
    assessment_id: UUID,
    ctx: AuthContext = Depends(get_auth_context),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    return get_order_assessment_detail(
        db, organization_id=ctx.organization_id, assessment_id=assessment_id
    )


@router.post("/{assessment_id}/cancel")
def cancel_order_assessment_route(
    assessment_id: UUID,
    ctx: AuthContext = Depends(require_roles(*WRITE_ROLES)),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    return cancel_order_assessment(
        db,
        organization_id=ctx.organization_id,
        actor_id=ctx.user_id,
        assessment_id=assessment_id,
    )
