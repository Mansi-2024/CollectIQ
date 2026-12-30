"""Additive Phase D ORM models: line items, dispute resolution, evidence & timeline.

Strictly backward-compatible: existing invoices without line items and existing disputes
continue working unmodified. All financial columns use NUMERIC(14, 2) / Decimal and every
entity enforces `organization_id` tenant scoping.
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
    UniqueConstraint,
    Uuid,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.database.session import Base
from app.models.base_mixins import TimestampMixin, UUIDPrimaryKeyMixin, utc_now

MONEY = Numeric(14, 2)
QTY = Numeric(12, 3)


class InvoiceLineItem(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "invoice_line_items"
    __table_args__ = (
        UniqueConstraint("organization_id", "invoice_id", "line_number", name="uq_inv_line_num"),
        Index("ix_inv_lines_org_invoice", "organization_id", "invoice_id"),
        CheckConstraint("quantity > 0", name="ck_inv_line_qty_pos"),
        CheckConstraint("unit_price >= 0", name="ck_inv_line_unit_price_nonneg"),
        CheckConstraint("discount_amount >= 0", name="ck_inv_line_discount_nonneg"),
        CheckConstraint("tax_amount >= 0", name="ck_inv_line_tax_nonneg"),
        CheckConstraint("final_line_amount >= 0", name="ck_inv_line_final_nonneg"),
    )

    organization_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("organizations.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    invoice_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("invoices.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    line_number: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    description: Mapped[str] = mapped_column(String(240), nullable=False)
    quantity: Mapped[Decimal] = mapped_column(QTY, nullable=False)
    unit: Mapped[str] = mapped_column(String(24), default="pcs", nullable=False)
    unit_price: Mapped[Decimal] = mapped_column(MONEY, nullable=False)
    discount_pct: Mapped[Decimal] = mapped_column(
        Numeric(5, 2), default=Decimal("0.00"), nullable=False
    )
    discount_amount: Mapped[Decimal] = mapped_column(MONEY, default=Decimal("0.00"), nullable=False)
    tax_rate_pct: Mapped[Decimal] = mapped_column(
        Numeric(5, 2), default=Decimal("0.00"), nullable=False
    )
    tax_amount: Mapped[Decimal] = mapped_column(MONEY, default=Decimal("0.00"), nullable=False)
    final_line_amount: Mapped[Decimal] = mapped_column(MONEY, nullable=False)
    delivered_quantity: Mapped[Decimal | None] = mapped_column(QTY, nullable=True)


class DisputeLineAllocation(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "dispute_line_allocations"
    __table_args__ = (
        Index("ix_disp_alloc_org_dispute", "organization_id", "dispute_id"),
        Index("ix_disp_alloc_org_invoice", "organization_id", "invoice_id"),
        Index("ix_disp_alloc_line_status", "invoice_line_item_id", "status"),
        CheckConstraint(
            "disputed_quantity IS NULL OR disputed_quantity >= 0",
            name="ck_disp_alloc_qty_nonneg",
        ),
        CheckConstraint(
            "claimed_amount IS NULL OR claimed_amount >= 0",
            name="ck_disp_alloc_claimed_nonneg",
        ),
        CheckConstraint(
            "confirmed_amount IS NULL OR confirmed_amount >= 0",
            name="ck_disp_alloc_confirmed_nonneg",
        ),
    )

    organization_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("organizations.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    dispute_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("disputes.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    invoice_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("invoices.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    invoice_line_item_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("invoice_line_items.id", ondelete="SET NULL"),
        nullable=True,
    )
    disputed_quantity: Mapped[Decimal | None] = mapped_column(QTY, nullable=True)
    claimed_unit_price: Mapped[Decimal | None] = mapped_column(MONEY, nullable=True)
    claimed_amount: Mapped[Decimal | None] = mapped_column(MONEY, nullable=True)
    confirmed_amount: Mapped[Decimal | None] = mapped_column(MONEY, nullable=True)
    allocation_basis: Mapped[str] = mapped_column(
        String(48), default="manual_amount", nullable=False
    )
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    status: Mapped[str] = mapped_column(String(24), default="active", nullable=False)


class DisputeEvidence(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "dispute_evidence"
    __table_args__ = (
        Index("ix_disp_ev_org_dispute", "organization_id", "dispute_id"),
        Index("ix_disp_ev_org_sha", "organization_id", "dispute_id", "sha256_hash"),
        CheckConstraint("file_size_bytes >= 0", name="ck_disp_ev_size_nonneg"),
    )

    organization_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("organizations.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    dispute_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("disputes.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    invoice_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("invoices.id", ondelete="SET NULL"),
        nullable=True,
    )
    checklist_key: Mapped[str] = mapped_column(String(64), default="other", nullable=False)
    original_filename: Mapped[str] = mapped_column(String(255), nullable=False)
    storage_key: Mapped[str] = mapped_column(String(255), unique=True, nullable=False)
    storage_backend: Mapped[str] = mapped_column(
        String(32), default="local_private", nullable=False
    )
    mime_type: Mapped[str] = mapped_column(String(100), nullable=False)
    file_size_bytes: Mapped[int] = mapped_column(Integer, nullable=False)
    sha256_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    uploaded_by_type: Mapped[str] = mapped_column(String(24), default="user", nullable=False)
    uploaded_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    is_customer_visible: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    is_synthetic: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    status: Mapped[str] = mapped_column(String(24), default="active", nullable=False)


class DisputeEvent(UUIDPrimaryKeyMixin, Base):
    __tablename__ = "dispute_events"
    __table_args__ = (
        Index("ix_disp_events_org_dispute_created", "organization_id", "dispute_id", "created_at"),
    )

    organization_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("organizations.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    dispute_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("disputes.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    actor_type: Mapped[str] = mapped_column(String(24), default="user", nullable=False)
    actor_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    actor_name: Mapped[str | None] = mapped_column(String(160), nullable=True)
    source: Mapped[str] = mapped_column(String(48), default="workspace", nullable=False)
    event_type: Mapped[str] = mapped_column(String(64), nullable=False)
    from_status: Mapped[str | None] = mapped_column(String(32), nullable=True)
    to_status: Mapped[str | None] = mapped_column(String(32), nullable=True)
    amount: Mapped[Decimal | None] = mapped_column(MONEY, nullable=True)
    summary: Mapped[str] = mapped_column(Text, nullable=False)
    details_json: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    is_customer_visible: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    approval_request_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("approval_requests.id", ondelete="SET NULL"),
        nullable=True,
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, nullable=False
    )


class DisputeResolutionProposal(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "dispute_resolution_proposals"
    __table_args__ = (Index("ix_disp_prop_org_dispute", "organization_id", "dispute_id"),)

    organization_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("organizations.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    dispute_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("disputes.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    option_type: Mapped[str] = mapped_column(String(64), nullable=False)
    title: Mapped[str] = mapped_column(String(180), nullable=False)
    proposed_immediate_payment: Mapped[Decimal | None] = mapped_column(MONEY, nullable=True)
    estimated_replacement_cost: Mapped[Decimal | None] = mapped_column(MONEY, nullable=True)
    estimated_transport_cost: Mapped[Decimal | None] = mapped_column(MONEY, nullable=True)
    estimated_inspection_cost: Mapped[Decimal | None] = mapped_column(MONEY, nullable=True)
    proposed_adjustment_amount: Mapped[Decimal | None] = mapped_column(MONEY, nullable=True)
    expected_resolution_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    customer_agreed_payment_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    rationale: Mapped[str | None] = mapped_column(Text, nullable=True)
    assumptions_json: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    approval_request_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("approval_requests.id", ondelete="SET NULL"),
        nullable=True,
    )
    status: Mapped[str] = mapped_column(String(32), default="draft", nullable=False)
    customer_response_note: Mapped[str | None] = mapped_column(Text, nullable=True)
    is_customer_visible: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    version: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    created_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )


class DisputeCommunication(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "dispute_communications"
    __table_args__ = (Index("ix_disp_comm_org_dispute", "organization_id", "dispute_id"),)

    organization_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("organizations.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    dispute_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("disputes.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    language: Mapped[str] = mapped_column(String(24), default="english", nullable=False)
    tone: Mapped[str] = mapped_column(String(32), default="professional", nullable=False)
    subject: Mapped[str | None] = mapped_column(String(200), nullable=True)
    body_text: Mapped[str] = mapped_column(Text, nullable=False)
    provider_name: Mapped[str] = mapped_column(String(48), default="manual", nullable=False)
    model_name: Mapped[str | None] = mapped_column(String(80), nullable=True)
    approval_request_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("approval_requests.id", ondelete="SET NULL"),
        nullable=True,
    )
    payload_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    status: Mapped[str] = mapped_column(String(32), default="draft", nullable=False)
    created_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
