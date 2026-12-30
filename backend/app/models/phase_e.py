"""Additive Phase E ORM models: Check Before Selling assessments & Ask CollectIQ assistant.

All tables enforce `organization_id` tenant scoping; assistant conversations, messages,
action proposals, and tool executions are additionally scoped to `user_id` for privacy.
"""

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
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    Uuid,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.database.session import Base
from app.models.base_mixins import TimestampMixin, UUIDPrimaryKeyMixin, utc_now

MONEY = Numeric(14, 2)


class OrderAssessment(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "order_assessments"
    __table_args__ = (
        Index("ix_order_assess_org_customer", "organization_id", "customer_id"),
        Index("ix_order_assess_org_created", "organization_id", "created_at"),
        CheckConstraint("proposed_order_amount > 0", name="ck_order_assess_amt_pos"),
        CheckConstraint("advance_amount >= 0", name="ck_order_assess_adv_nonneg"),
    )

    organization_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("organizations.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    customer_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("customers.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    customer_name_snapshot: Mapped[str] = mapped_column(String(200), nullable=False)
    order_reference: Mapped[str | None] = mapped_column(String(80), nullable=True)
    currency: Mapped[str] = mapped_column(String(3), default="INR", nullable=False)
    proposed_order_amount: Mapped[Decimal] = mapped_column(MONEY, nullable=False)
    advance_amount: Mapped[Decimal] = mapped_column(MONEY, default=Decimal("0.00"), nullable=False)
    advance_pct: Mapped[Decimal] = mapped_column(
        Numeric(5, 2), default=Decimal("0.00"), nullable=False
    )
    proposed_payment_terms_days: Mapped[int] = mapped_column(Integer, default=30, nullable=False)
    expected_delivery_date: Mapped[date] = mapped_column(Date, nullable=False)
    expected_invoice_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    estimated_fulfilment_cost: Mapped[Decimal | None] = mapped_column(MONEY, nullable=True)
    fulfilment_cost_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    transportation_cost: Mapped[Decimal | None] = mapped_column(MONEY, nullable=True)
    exposure_limit_amount: Mapped[Decimal | None] = mapped_column(MONEY, nullable=True)
    minimum_cash_buffer: Mapped[Decimal | None] = mapped_column(MONEY, nullable=True)

    current_outstanding: Mapped[Decimal] = mapped_column(
        MONEY, default=Decimal("0.00"), nullable=False
    )
    current_overdue: Mapped[Decimal] = mapped_column(MONEY, default=Decimal("0.00"), nullable=False)
    combined_exposure: Mapped[Decimal] = mapped_column(MONEY, nullable=False)
    minimum_required_advance: Mapped[Decimal | None] = mapped_column(MONEY, nullable=True)
    assessment_category: Mapped[str] = mapped_column(
        String(48), default="within_usual_terms", nullable=False
    )
    summary_json: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)
    scenarios_json: Mapped[list[dict[str, Any]]] = mapped_column(JSON, default=list, nullable=False)
    evidence_json: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    status: Mapped[str] = mapped_column(String(24), default="saved", nullable=False)
    created_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )


class AssistantConversation(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "assistant_conversations"
    __table_args__ = (
        Index("ix_asst_conv_org_user", "organization_id", "user_id", "last_message_at"),
    )

    organization_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("organizations.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    user_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    title: Mapped[str] = mapped_column(String(160), default="New conversation", nullable=False)
    context_json: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)
    is_archived: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    last_message_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, nullable=False
    )


class AssistantMessage(UUIDPrimaryKeyMixin, Base):
    __tablename__ = "assistant_messages"
    __table_args__ = (
        Index("ix_asst_msg_org_conv_created", "organization_id", "conversation_id", "created_at"),
    )

    organization_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("organizations.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    conversation_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("assistant_conversations.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    role: Mapped[str] = mapped_column(String(16), nullable=False)
    content: Mapped[str] = mapped_column(Text, nullable=False)
    response_type: Mapped[str] = mapped_column(String(48), default="text", nullable=False)
    structured_json: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    provider_name: Mapped[str] = mapped_column(
        String(48), default="deterministic_tools", nullable=False
    )
    model_name: Mapped[str | None] = mapped_column(String(80), nullable=True)
    data_as_of: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, nullable=False
    )


class AssistantActionProposal(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "assistant_action_proposals"
    __table_args__ = (
        Index("ix_asst_action_org_user_status", "organization_id", "user_id", "status"),
    )

    organization_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("organizations.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    user_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    conversation_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("assistant_conversations.id", ondelete="SET NULL"),
        nullable=True,
    )
    action_type: Mapped[str] = mapped_column(String(64), nullable=False)
    preview_title: Mapped[str] = mapped_column(String(180), nullable=False)
    preview_summary: Mapped[str] = mapped_column(Text, nullable=False)
    payload_json: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)
    payload_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    risk_level: Mapped[str] = mapped_column(String(16), default="medium", nullable=False)
    status: Mapped[str] = mapped_column(String(24), default="pending", nullable=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    confirmed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    result_json: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)


class AssistantToolExecution(UUIDPrimaryKeyMixin, Base):
    __tablename__ = "assistant_tool_executions"
    __table_args__ = (Index("ix_asst_tool_org_conv", "organization_id", "conversation_id"),)

    organization_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("organizations.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    user_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
    )
    conversation_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("assistant_conversations.id", ondelete="CASCADE"),
        nullable=True,
    )
    tool_name: Mapped[str] = mapped_column(String(80), nullable=False)
    permission_level: Mapped[str] = mapped_column(String(24), default="read", nullable=False)
    redacted_args_json: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)
    output_summary_json: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    status: Mapped[str] = mapped_column(String(24), default="executed", nullable=False)
    latency_ms: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, nullable=False
    )
