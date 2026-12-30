"""Additive ORM models for Goal-Based Collection Planning (Phase B)."""

from __future__ import annotations

import uuid
from datetime import date, datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import (
    JSON,
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    Uuid,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.database.session import Base
from app.models.base_mixins import TimestampMixin, UUIDPrimaryKeyMixin, utc_now

MONEY = Numeric(14, 2)


class CollectionGoal(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "collection_goals"
    __table_args__ = (
        Index("ix_collection_goals_org_status", "organization_id", "status"),
        Index("ix_collection_goals_org_deadline", "organization_id", "deadline"),
        CheckConstraint("target_amount > 0", name="ck_collection_goals_target_pos"),
        CheckConstraint("reserved_cash >= 0", name="ck_collection_goals_reserved_nonneg"),
        CheckConstraint("minimum_cash_buffer >= 0", name="ck_collection_goals_buffer_nonneg"),
    )

    organization_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("organizations.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    created_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    name: Mapped[str] = mapped_column(String(160), nullable=False)
    purpose: Mapped[str] = mapped_column(String(48), default="custom", nullable=False)
    target_amount: Mapped[Decimal] = mapped_column(MONEY, nullable=False)
    currency: Mapped[str] = mapped_column(String(3), default="INR", nullable=False)
    deadline: Mapped[date] = mapped_column(Date, nullable=False)
    opening_cash_source: Mapped[str] = mapped_column(
        String(24), default="organization", nullable=False
    )
    opening_cash_override: Mapped[Decimal | None] = mapped_column(MONEY, nullable=True)
    reserved_cash: Mapped[Decimal] = mapped_column(
        MONEY, default=Decimal("0.00"), nullable=False
    )
    minimum_cash_buffer: Mapped[Decimal] = mapped_column(
        MONEY, default=Decimal("0.00"), nullable=False
    )
    linked_obligation_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("cashflow_obligations.id", ondelete="SET NULL"),
        nullable=True,
    )
    strategy: Mapped[str] = mapped_column(String(32), default="balanced", nullable=False)
    excluded_customer_ids_json: Mapped[list[str]] = mapped_column(
        JSON, default=list, nullable=False
    )
    max_customer_contacts: Mapped[int | None] = mapped_column(Integer, nullable=True)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    status: Mapped[str] = mapped_column(String(24), default="active", nullable=False)
    active_version: Mapped[int] = mapped_column(Integer, default=1, nullable=False)


class CollectionPlan(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "collection_plans"
    __table_args__ = (
        UniqueConstraint("goal_id", "version", name="uq_collection_plans_goal_version"),
        Index("ix_collection_plans_org_goal", "organization_id", "goal_id"),
    )

    organization_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("organizations.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    goal_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("collection_goals.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    strategy: Mapped[str] = mapped_column(String(32), nullable=False)
    status: Mapped[str] = mapped_column(String(24), default="proposed", nullable=False)
    is_current: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    snapshot_json: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)
    revision_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class CollectionPlanItem(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "collection_plan_items"
    __table_args__ = (
        Index("ix_collection_plan_items_org_plan", "organization_id", "plan_id"),
        CheckConstraint("requested_amount >= 0", name="ck_plan_items_requested_nonneg"),
    )

    organization_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("organizations.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    plan_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("collection_plans.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    customer_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("customers.id", ondelete="RESTRICT"),
        nullable=False,
    )
    invoice_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("invoices.id", ondelete="RESTRICT"),
        nullable=False,
    )
    action_type: Mapped[str] = mapped_column(String(48), nullable=False)
    outstanding_at_plan: Mapped[Decimal] = mapped_column(MONEY, nullable=False)
    requested_amount: Mapped[Decimal] = mapped_column(MONEY, nullable=False)
    baseline_expected_before_deadline: Mapped[Decimal] = mapped_column(
        MONEY, default=Decimal("0.00"), nullable=False
    )
    potentially_accelerated_amount: Mapped[Decimal] = mapped_column(
        MONEY, default=Decimal("0.00"), nullable=False
    )
    recommended_date: Mapped[date] = mapped_column(Date, nullable=False)
    ranking_score: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    reason_text: Mapped[str] = mapped_column(Text, nullable=False)
    restriction_flags_json: Mapped[list[str]] = mapped_column(JSON, default=list, nullable=False)
    status: Mapped[str] = mapped_column(String(24), default="proposed", nullable=False)
    linked_task_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("collection_tasks.id", ondelete="SET NULL"),
        nullable=True,
    )
    payload_sha256: Mapped[str] = mapped_column(String(64), nullable=False)


class CollectionGoalAllocation(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "collection_goal_allocations"
    __table_args__ = (
        UniqueConstraint("goal_id", "invoice_id", name="uq_goal_alloc_goal_invoice"),
        Index("ix_goal_alloc_org_invoice", "organization_id", "invoice_id"),
        CheckConstraint("allocated_amount >= 0", name="ck_goal_alloc_nonneg"),
    )

    organization_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("organizations.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    goal_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("collection_goals.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    customer_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("customers.id", ondelete="RESTRICT"),
        nullable=False,
    )
    invoice_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("invoices.id", ondelete="RESTRICT"),
        nullable=False,
    )
    allocated_amount: Mapped[Decimal] = mapped_column(MONEY, nullable=False)
    verified_received_amount: Mapped[Decimal] = mapped_column(
        MONEY, default=Decimal("0.00"), nullable=False
    )
    status: Mapped[str] = mapped_column(String(24), default="active", nullable=False)


class CollectionPlanRevision(UUIDPrimaryKeyMixin, Base):
    __tablename__ = "collection_plan_revisions"
    __table_args__ = (
        Index("ix_plan_revisions_org_goal", "organization_id", "goal_id"),
    )

    organization_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("organizations.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    goal_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("collection_goals.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    from_version: Mapped[int | None] = mapped_column(Integer, nullable=True)
    to_version: Mapped[int] = mapped_column(Integer, nullable=False)
    trigger_type: Mapped[str] = mapped_column(String(48), nullable=False)
    reason: Mapped[str] = mapped_column(Text, nullable=False)
    summary_json: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)
    created_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, nullable=False
    )
