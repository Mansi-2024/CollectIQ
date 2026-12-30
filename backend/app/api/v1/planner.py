"""REST API endpoints for Goal-Based Collection Planning (Phase B)."""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import Any
from uuid import UUID

from fastapi import APIRouter, Depends, status
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.api.deps import AuthContext, get_auth_context, require_roles
from app.database.session import get_db
from app.models.enums import MembershipRole
from app.modules.planner.service import (
    approve_plan_items,
    cancel_goal,
    compare_strategies_for_goal,
    create_collection_goal,
    get_goal_detail,
    list_collection_goals,
    replan_goal,
)

router = APIRouter(prefix="/planner", tags=["collection_planner"])

WRITE_ROLES = (MembershipRole.OWNER, MembershipRole.ADMIN, MembershipRole.FINANCE)


class GoalCreateRequest(BaseModel):
    name: str = Field(min_length=2, max_length=160)
    purpose: str = Field(default="custom", max_length=48)
    target_amount: Decimal = Field(gt=Decimal("0"))
    deadline: date
    opening_cash_source: str = Field(default="organization", max_length=24)
    opening_cash_override: Decimal | None = Field(default=None, ge=Decimal("0"))
    reserved_cash: Decimal = Field(default=Decimal("0.00"), ge=Decimal("0"))
    minimum_cash_buffer: Decimal = Field(default=Decimal("0.00"), ge=Decimal("0"))
    linked_obligation_id: UUID | None = None
    strategy: str = Field(default="balanced", max_length=32)
    excluded_customer_ids: list[UUID] = Field(default_factory=list)
    max_customer_contacts: int | None = Field(default=None, ge=1, le=200)
    notes: str | None = Field(default=None, max_length=1000)


class GoalReplanRequest(BaseModel):
    strategy: str | None = None
    reason: str = Field(
        default="Updated collection plan requested.", min_length=2, max_length=500
    )
    new_deadline: date | None = None
    add_excluded_customer_id: UUID | None = None


class PlanApproveRequest(BaseModel):
    item_ids: list[UUID] = Field(min_length=1, max_length=100)
    adjusted_amounts: dict[str, Decimal] = Field(default_factory=dict)


@router.get("/goals")
def list_goals_route(
    ctx: AuthContext = Depends(get_auth_context),
    db: Session = Depends(get_db),
) -> list[dict[str, Any]]:
    return list_collection_goals(
        db, organization_id=ctx.organization_id, timezone_name=ctx.organization.timezone
    )


@router.post("/goals", status_code=status.HTTP_201_CREATED)
def create_goal_route(
    payload: GoalCreateRequest,
    ctx: AuthContext = Depends(require_roles(*WRITE_ROLES)),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    return create_collection_goal(
        db,
        organization_id=ctx.organization_id,
        actor_id=ctx.user_id,
        name=payload.name,
        purpose=payload.purpose,
        target_amount=payload.target_amount,
        deadline=payload.deadline,
        opening_cash_source=payload.opening_cash_source,
        opening_cash_override=payload.opening_cash_override,
        reserved_cash=payload.reserved_cash,
        minimum_cash_buffer=payload.minimum_cash_buffer,
        linked_obligation_id=payload.linked_obligation_id,
        strategy=payload.strategy,
        excluded_customer_ids=payload.excluded_customer_ids,
        max_customer_contacts=payload.max_customer_contacts,
        notes=payload.notes,
        timezone_name=ctx.organization.timezone,
        request_id=ctx.request_id,
    )


@router.get("/goals/{goal_id}")
def get_goal_route(
    goal_id: UUID,
    ctx: AuthContext = Depends(get_auth_context),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    return get_goal_detail(
        db,
        organization_id=ctx.organization_id,
        goal_id=goal_id,
        timezone_name=ctx.organization.timezone,
    )


@router.get("/goals/{goal_id}/compare")
def compare_strategies_route(
    goal_id: UUID,
    ctx: AuthContext = Depends(get_auth_context),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    return compare_strategies_for_goal(
        db,
        organization_id=ctx.organization_id,
        goal_id=goal_id,
        timezone_name=ctx.organization.timezone,
    )


@router.post("/goals/{goal_id}/replan")
def replan_goal_route(
    goal_id: UUID,
    payload: GoalReplanRequest,
    ctx: AuthContext = Depends(require_roles(*WRITE_ROLES)),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    return replan_goal(
        db,
        organization_id=ctx.organization_id,
        actor_id=ctx.user_id,
        goal_id=goal_id,
        strategy=payload.strategy,
        reason=payload.reason,
        new_deadline=payload.new_deadline,
        add_excluded_customer_id=payload.add_excluded_customer_id,
        timezone_name=ctx.organization.timezone,
        request_id=ctx.request_id,
    )


@router.post("/goals/{goal_id}/approve")
def approve_plan_items_route(
    goal_id: UUID,
    payload: PlanApproveRequest,
    ctx: AuthContext = Depends(require_roles(*WRITE_ROLES)),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    return approve_plan_items(
        db,
        organization_id=ctx.organization_id,
        actor_id=ctx.user_id,
        goal_id=goal_id,
        item_ids=payload.item_ids,
        adjusted_amounts=payload.adjusted_amounts,
        timezone_name=ctx.organization.timezone,
        request_id=ctx.request_id,
    )


@router.post("/goals/{goal_id}/cancel")
def cancel_goal_route(
    goal_id: UUID,
    ctx: AuthContext = Depends(require_roles(*WRITE_ROLES)),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    return cancel_goal(
        db,
        organization_id=ctx.organization_id,
        actor_id=ctx.user_id,
        goal_id=goal_id,
        request_id=ctx.request_id,
    )
