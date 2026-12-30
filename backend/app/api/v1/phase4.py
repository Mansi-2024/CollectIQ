"""Phase 4 API routes: Cash Rescue Engine, Digital Twin, MSME Protection & Unified Action Centre."""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import Any
from uuid import UUID

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.api.deps import AuthContext, get_auth_context, require_roles
from app.database.session import get_db
from app.models.enums import MembershipRole
from app.modules.action_centre.service import complete_collection_task, list_unified_actions
from app.modules.msme.service import (
    calculate_msmed_indicative_interest,
    evaluate_msme_portfolio,
)
from app.modules.receivables.money import business_today
from app.modules.rescue.service import (
    approve_rescue_actions,
    generate_cash_rescue_plan,
    list_saved_scenarios,
    simulate_digital_twin,
)

router = APIRouter(tags=["phase4_differentiators"])

WRITE_ROLES = (MembershipRole.OWNER, MembershipRole.ADMIN, MembershipRole.FINANCE)


class RescueApproveAction(BaseModel):
    customer_id: UUID
    invoice_id: UUID | None = None
    action_type: str = Field(min_length=2, max_length=64)
    title: str | None = Field(default=None, max_length=200)
    target_amount: Decimal = Field(default=Decimal("0.00"), ge=Decimal("0"))
    rationale: str = Field(default="", max_length=500)


class RescueApproveRequest(BaseModel):
    actions: list[RescueApproveAction] = Field(min_length=1, max_length=50)


class TwinInvoiceOverride(BaseModel):
    invoice_id: UUID
    delay_shift_days: int | None = Field(default=None, ge=-60, le=180)
    override_amount: Decimal | None = Field(default=None, ge=Decimal("0"))


class TwinExtraObligation(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    amount: Decimal = Field(gt=Decimal("0"))
    due_date: date


class TwinSimulateRequest(BaseModel):
    scenario_name: str = Field(default="Custom Scenario", max_length=80)
    opening_cash: Decimal | None = None
    horizon_weeks: int = Field(default=12, ge=4, le=26)
    collection_capacity_pct: int = Field(default=100, ge=25, le=100)
    invoice_overrides: list[TwinInvoiceOverride] = Field(default_factory=list)
    extra_obligations: list[TwinExtraObligation] = Field(default_factory=list)
    save_scenario: bool = False


class MsmeInterestRequest(BaseModel):
    principal: Decimal = Field(gt=Decimal("0"))
    acceptance_date: date
    agreed_credit_days: int | None = Field(default=30, ge=0, le=365)
    has_written_agreement: bool = True
    as_of_date: date | None = None
    rbi_bank_rate_annual_pct: Decimal = Field(
        default=Decimal("6.75"), ge=Decimal("0"), le=Decimal("25")
    )
    rate_effective_note: str = Field(
        default="User-supplied RBI Bank Rate (verify latest on rbi.org.in)", max_length=200
    )


class TaskCompleteRequest(BaseModel):
    completion_notes: str = Field(default="", max_length=500)


# --- Cash Rescue Engine ---


@router.get("/cashiq/rescue-plan")
def get_rescue_plan_route(
    opening_cash: Decimal | None = Query(default=None),
    horizon_weeks: int = Query(default=8, ge=4, le=26),
    max_actions: int = Query(default=12, ge=1, le=30),
    minimum_cash_buffer: Decimal = Query(default=Decimal("0.00"), ge=0),
    ctx: AuthContext = Depends(get_auth_context),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    resolved_opening = (
        opening_cash if opening_cash is not None else ctx.organization.available_cash
    )
    return generate_cash_rescue_plan(
        db,
        organization_id=ctx.organization_id,
        opening_cash=resolved_opening,
        horizon_weeks=horizon_weeks,
        max_actions=max_actions,
        minimum_cash_buffer=minimum_cash_buffer,
        timezone_name=ctx.organization.timezone,
    )


@router.post("/cashiq/rescue-plan/approve")
def approve_rescue_plan_route(
    payload: RescueApproveRequest,
    ctx: AuthContext = Depends(require_roles(*WRITE_ROLES)),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    return approve_rescue_actions(
        db,
        organization_id=ctx.organization_id,
        actor_id=ctx.user_id,
        actions=[a.model_dump(mode="json") for a in payload.actions],
        request_id=ctx.request_id,
    )


# --- Collection Digital Twin (What-If Simulator) ---


@router.post("/cashiq/simulate")
def simulate_twin_route(
    payload: TwinSimulateRequest,
    ctx: AuthContext = Depends(get_auth_context),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    resolved_opening = (
        payload.opening_cash
        if payload.opening_cash is not None
        else ctx.organization.available_cash
    )
    return simulate_digital_twin(
        db,
        organization_id=ctx.organization_id,
        scenario_name=payload.scenario_name,
        opening_cash=resolved_opening,
        horizon_weeks=payload.horizon_weeks,
        invoice_overrides=[o.model_dump(mode="json") for o in payload.invoice_overrides],
        extra_obligations=[o.model_dump(mode="json") for o in payload.extra_obligations],
        collection_capacity_pct=payload.collection_capacity_pct,
        save_scenario=payload.save_scenario,
        timezone_name=ctx.organization.timezone,
    )


@router.get("/cashiq/scenarios")
def list_twin_scenarios_route(
    ctx: AuthContext = Depends(get_auth_context),
    db: Session = Depends(get_db),
) -> list[dict[str, Any]]:
    return list_saved_scenarios(db, organization_id=ctx.organization_id)


# --- MSME Payment Protection Assistant ---


@router.get("/msme/protection")
def get_msme_protection_route(
    enterprise_class: str = Query(default="unknown"),
    has_udyam_registration: bool = Query(default=False),
    activity_type: str = Query(default="manufacturing"),
    has_written_agreement: bool = Query(default=True),
    rbi_bank_rate_annual_pct: Decimal = Query(
        default=Decimal("6.75"), ge=0, le=25
    ),
    ctx: AuthContext = Depends(get_auth_context),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    return evaluate_msme_portfolio(
        db,
        organization_id=ctx.organization_id,
        enterprise_class=enterprise_class,
        has_udyam_registration=has_udyam_registration,
        activity_type=activity_type,
        has_written_agreement=has_written_agreement,
        rbi_bank_rate_annual_pct=rbi_bank_rate_annual_pct,
        timezone_name=ctx.organization.timezone,
    )


@router.post("/msme/interest-calculator")
def calculate_msme_interest_route(
    payload: MsmeInterestRequest,
    ctx: AuthContext = Depends(get_auth_context),
) -> dict[str, Any]:
    return calculate_msmed_indicative_interest(
        principal=payload.principal,
        acceptance_date=payload.acceptance_date,
        agreed_credit_days=payload.agreed_credit_days,
        has_written_agreement=payload.has_written_agreement,
        as_of_date=payload.as_of_date or business_today(ctx.organization.timezone),
        rbi_bank_rate_annual_pct=payload.rbi_bank_rate_annual_pct,
        rate_effective_note=payload.rate_effective_note,
    )


# --- Unified Intelligent Action Centre ---


@router.get("/action-centre")
def list_action_centre_route(
    category: str | None = Query(default=None),
    priority: str | None = Query(default=None),
    search: str | None = Query(default=None),
    opening_cash_hint: str | None = Query(default=None),
    ctx: AuthContext = Depends(get_auth_context),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    resolved_hint = (
        opening_cash_hint
        if opening_cash_hint is not None
        else (
            f"{ctx.organization.available_cash:.2f}"
            if ctx.organization.available_cash is not None
            else None
        )
    )
    return list_unified_actions(
        db,
        organization_id=ctx.organization_id,
        category=category,
        priority=priority,
        search=search,
        opening_cash_hint=resolved_hint,
        timezone_name=ctx.organization.timezone,
    )


@router.post("/action-centre/tasks/{task_id}/complete")
def complete_task_route(
    task_id: UUID,
    payload: TaskCompleteRequest,
    ctx: AuthContext = Depends(require_roles(*WRITE_ROLES)),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    return complete_collection_task(
        db,
        organization_id=ctx.organization_id,
        actor_id=ctx.user_id,
        task_id=task_id,
        completion_notes=payload.completion_notes,
        request_id=ctx.request_id,
    )
