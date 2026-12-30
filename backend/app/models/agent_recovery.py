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


# --- Conversations & Multilingual Messaging ---


class Conversation(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "conversations"
    __table_args__ = (Index("ix_conversations_org_customer", "organization_id", "customer_id"),)

    organization_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("organizations.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    customer_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("customers.id", ondelete="RESTRICT"),
        nullable=True,
        index=True,
    )
    channel: Mapped[str] = mapped_column(String(32), default="whatsapp_import", nullable=False)
    external_thread_id: Mapped[str | None] = mapped_column(String(160), nullable=True)
    title: Mapped[str | None] = mapped_column(String(200), nullable=True)
    created_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )


class ConversationMessage(UUIDPrimaryKeyMixin, Base):
    __tablename__ = "conversation_messages"
    __table_args__ = (Index("ix_conv_messages_org_conv", "organization_id", "conversation_id"),)

    organization_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("organizations.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    conversation_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("conversations.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    direction: Mapped[str] = mapped_column(String(16), default="inbound", nullable=False)
    sender_name: Mapped[str | None] = mapped_column(String(160), nullable=True)
    sender_identifier: Mapped[str | None] = mapped_column(String(160), nullable=True)
    raw_text: Mapped[str] = mapped_column(Text, nullable=False)
    message_timestamp: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    language: Mapped[str | None] = mapped_column(String(32), nullable=True)
    provider_message_id: Mapped[str | None] = mapped_column(String(160), nullable=True)
    ai_analysis_status: Mapped[str] = mapped_column(
        String(32), default="not_analyzed", nullable=False
    )
    ai_provider: Mapped[str | None] = mapped_column(String(48), nullable=True)
    ai_model: Mapped[str | None] = mapped_column(String(80), nullable=True)
    extraction_json: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, nullable=False
    )


# --- Promise-to-Pay Intelligence ---


class PaymentCommitment(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "payment_commitments"
    __table_args__ = (
        Index(
            "ix_commitments_org_status_date", "organization_id", "status", "expected_payment_date"
        ),
        Index("ix_commitments_org_customer", "organization_id", "customer_id"),
    )

    organization_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("organizations.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    customer_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("customers.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    invoice_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("invoices.id", ondelete="RESTRICT"),
        nullable=True,
        index=True,
    )
    conversation_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("conversations.id", ondelete="SET NULL"), nullable=True
    )
    message_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("conversation_messages.id", ondelete="SET NULL"),
        nullable=True,
    )
    promised_amount: Mapped[Decimal | None] = mapped_column(MONEY, nullable=True)
    fulfilled_amount: Mapped[Decimal] = mapped_column(
        MONEY, default=Decimal("0.00"), nullable=False
    )
    currency: Mapped[str] = mapped_column(String(3), default="INR", nullable=False)
    expected_payment_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    date_derivation_note: Mapped[str | None] = mapped_column(String(240), nullable=True)
    promise_type: Mapped[str] = mapped_column(String(24), default="unknown", nullable=False)
    is_partial: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    is_conditional: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    extraction_confidence: Mapped[float | None] = mapped_column(Float, nullable=True)
    confirmation_status: Mapped[str] = mapped_column(
        String(24), default="awaiting_review", nullable=False
    )
    status: Mapped[str] = mapped_column(String(32), default="awaiting_review", nullable=False)
    supporting_text: Mapped[str | None] = mapped_column(Text, nullable=True)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    confirmed_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )


# --- Dispute Intelligence ---


class Dispute(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "disputes"
    __table_args__ = (
        Index("ix_disputes_org_status", "organization_id", "status"),
        Index("ix_disputes_org_invoice", "organization_id", "invoice_id"),
    )

    organization_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("organizations.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    customer_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("customers.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    invoice_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("invoices.id", ondelete="RESTRICT"),
        nullable=True,
        index=True,
    )
    message_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("conversation_messages.id", ondelete="SET NULL"),
        nullable=True,
    )
    category: Mapped[str] = mapped_column(
        String(48), default="general_invoice_dispute", nullable=False
    )
    dispute_categories_json: Mapped[list[str] | None] = mapped_column(JSON, nullable=True)
    description: Mapped[str] = mapped_column(Text, nullable=False)
    disputed_amount: Mapped[Decimal | None] = mapped_column(MONEY, nullable=True)
    confirmed_disputed_amount: Mapped[Decimal | None] = mapped_column(MONEY, nullable=True)
    eligible_collection_amount: Mapped[Decimal | None] = mapped_column(MONEY, nullable=True)
    disputed_quantity: Mapped[Decimal | None] = mapped_column(Numeric(12, 3), nullable=True)
    requested_resolution: Mapped[str | None] = mapped_column(String(64), nullable=True)
    calculation_basis: Mapped[str | None] = mapped_column(String(48), nullable=True)
    calculation_summary_json: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    source_channel: Mapped[str] = mapped_column(String(32), default="manual", nullable=False)
    partial_recovery_authorized: Mapped[bool] = mapped_column(
        Boolean, default=False, nullable=False
    )
    partial_recovery_authorized_amount: Mapped[Decimal | None] = mapped_column(MONEY, nullable=True)
    partial_recovery_authorized_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    partial_recovery_authorized_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    is_customer_visible: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    reopened_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    last_activity_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    version: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    evidence_refs: Mapped[list[dict[str, Any]]] = mapped_column(JSON, default=list, nullable=False)
    priority: Mapped[str] = mapped_column(String(16), default="medium", nullable=False)
    status: Mapped[str] = mapped_column(String(32), default="open", nullable=False)
    pause_reminders: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    assigned_user_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    resolution_notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    resolved_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )


# --- Collections Workflows & Policies ---


class CollectionTask(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "collection_tasks"
    __table_args__ = (
        Index("ix_collection_tasks_org_status_due", "organization_id", "status", "scheduled_for"),
    )

    organization_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("organizations.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    customer_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("customers.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    invoice_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("invoices.id", ondelete="RESTRICT"), nullable=True
    )
    task_type: Mapped[str] = mapped_column(String(48), default="follow_up", nullable=False)
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    scheduled_for: Mapped[date | None] = mapped_column(Date, nullable=True)
    priority: Mapped[str] = mapped_column(String(16), default="medium", nullable=False)
    status: Mapped[str] = mapped_column(String(24), default="open", nullable=False)
    paused_reason: Mapped[str | None] = mapped_column(String(240), nullable=True)
    assigned_user_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    completion_notes: Mapped[str | None] = mapped_column(Text, nullable=True)


class CollectionPolicy(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "collection_policies"

    organization_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("organizations.id", ondelete="RESTRICT"),
        unique=True,
        nullable=False,
    )
    preferred_channel: Mapped[str] = mapped_column(String(24), default="email", nullable=False)
    reminder_tone: Mapped[str] = mapped_column(String(24), default="polite", nullable=False)
    max_reminders_per_week: Mapped[int] = mapped_column(Integer, default=2, nullable=False)
    quiet_hours_start: Mapped[str] = mapped_column(String(5), default="19:00", nullable=False)
    quiet_hours_end: Mapped[str] = mapped_column(String(5), default="09:00", nullable=False)
    auto_pause_on_dispute: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    require_approval_for_all_actions: Mapped[bool] = mapped_column(
        Boolean, default=True, nullable=False
    )
    default_link_expiry_hours: Mapped[int] = mapped_column(Integer, default=168, nullable=False)


# --- Human Approval Centre (Backend-Enforced) ---


class ApprovalRequest(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "approval_requests"
    __table_args__ = (Index("ix_approvals_org_status", "organization_id", "status"),)

    organization_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("organizations.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    requested_by_type: Mapped[str] = mapped_column(String(24), default="agent", nullable=False)
    requested_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    action_type: Mapped[str] = mapped_column(String(64), nullable=False)
    customer_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("customers.id", ondelete="RESTRICT"), nullable=True
    )
    invoice_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("invoices.id", ondelete="RESTRICT"), nullable=True
    )
    related_entity_type: Mapped[str | None] = mapped_column(String(48), nullable=True)
    related_entity_id: Mapped[str | None] = mapped_column(String(80), nullable=True)
    payload_json: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)
    payload_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    explanation: Mapped[str] = mapped_column(Text, nullable=False)
    ai_rationale: Mapped[str | None] = mapped_column(Text, nullable=True)
    risk_level: Mapped[str] = mapped_column(String(16), default="medium", nullable=False)
    status: Mapped[str] = mapped_column(String(24), default="pending", nullable=False)
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    reviewed_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    rejection_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    executed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    execution_result: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    failure_reason: Mapped[str | None] = mapped_column(Text, nullable=True)


# --- Consent & Outbound Messaging ---


class CommunicationConsent(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "communication_consents"
    __table_args__ = (
        UniqueConstraint(
            "organization_id", "customer_id", "channel", "purpose", name="uq_consent_org_cust_ch_p"
        ),
    )

    organization_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("organizations.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    customer_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("customers.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    channel: Mapped[str] = mapped_column(String(24), nullable=False)
    purpose: Mapped[str] = mapped_column(String(48), default="collections", nullable=False)
    status: Mapped[str] = mapped_column(String(24), default="granted", nullable=False)
    source: Mapped[str] = mapped_column(String(80), default="manual_entry", nullable=False)
    consented_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    opted_out_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    reference_note: Mapped[str | None] = mapped_column(Text, nullable=True)


class OutboundMessage(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "outbound_messages"
    __table_args__ = (Index("ix_outbound_org_status", "organization_id", "delivery_status"),)

    organization_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("organizations.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    customer_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("customers.id", ondelete="RESTRICT"), nullable=False
    )
    invoice_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("invoices.id", ondelete="RESTRICT"), nullable=True
    )
    channel: Mapped[str] = mapped_column(String(24), nullable=False)
    recipient: Mapped[str] = mapped_column(String(160), nullable=False)
    template_name: Mapped[str | None] = mapped_column(String(120), nullable=True)
    body_text: Mapped[str] = mapped_column(Text, nullable=False)
    approval_request_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("approval_requests.id", ondelete="SET NULL"), nullable=True
    )
    provider_name: Mapped[str] = mapped_column(String(48), default="unconfigured", nullable=False)
    provider_message_id: Mapped[str | None] = mapped_column(String(160), nullable=True)
    delivery_status: Mapped[str] = mapped_column(String(32), default="draft", nullable=False)
    failure_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


# --- RecoverIQ Payment Links, Merchant Config & Webhooks ---


class MerchantPaymentConfig(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "merchant_payment_configs"

    organization_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("organizations.id", ondelete="RESTRICT"),
        unique=True,
        nullable=False,
    )
    provider: Mapped[str] = mapped_column(String(32), default="razorpay", nullable=False)
    mode: Mapped[str] = mapped_column(String(16), default="test", nullable=False)
    encrypted_key_id: Mapped[str | None] = mapped_column(Text, nullable=True)
    encrypted_key_secret: Mapped[str | None] = mapped_column(Text, nullable=True)
    encrypted_webhook_secret: Mapped[str | None] = mapped_column(Text, nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    verified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class PaymentLink(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "payment_links"
    __table_args__ = (
        Index("ix_payment_links_org_invoice", "organization_id", "invoice_id"),
        Index("ix_payment_links_org_status", "organization_id", "status"),
        CheckConstraint("amount > 0", name="ck_payment_links_amount_pos"),
    )

    organization_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("organizations.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    customer_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("customers.id", ondelete="RESTRICT"), nullable=False
    )
    invoice_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("invoices.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    provider: Mapped[str] = mapped_column(String(32), default="razorpay", nullable=False)
    mode: Mapped[str] = mapped_column(String(16), default="test", nullable=False)
    provider_link_id: Mapped[str | None] = mapped_column(String(160), nullable=True, index=True)
    short_url: Mapped[str | None] = mapped_column(Text, nullable=True)
    amount: Mapped[Decimal] = mapped_column(MONEY, nullable=False)
    currency: Mapped[str] = mapped_column(String(3), default="INR", nullable=False)
    status: Mapped[str] = mapped_column(String(32), default="created", nullable=False)
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    approval_request_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("approval_requests.id", ondelete="SET NULL"), nullable=True
    )
    payment_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("payments.id", ondelete="SET NULL"), nullable=True
    )
    provider_payload_summary: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    failure_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    is_simulated: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default="false", nullable=False
    )
    checkout_token_hash: Mapped[str | None] = mapped_column(
        String(64), nullable=True, unique=True, index=True
    )
    allow_partial_payments: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default="false", nullable=False
    )
    paid_amount: Mapped[Decimal] = mapped_column(
        MONEY, default=Decimal("0.00"), server_default="0.00", nullable=False
    )
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    last_outcome: Mapped[str | None] = mapped_column(String(32), nullable=True)
    receipt_number: Mapped[str | None] = mapped_column(String(80), nullable=True)


class SimulatedPaymentAttempt(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """Immutable audit record of each simulated checkout attempt (never real money)."""

    __tablename__ = "simulated_payment_attempts"
    __table_args__ = (
        UniqueConstraint("event_id", name="uq_sim_attempt_event_id"),
        UniqueConstraint("attempt_ref", name="uq_sim_attempt_ref"),
        UniqueConstraint("organization_id", "idempotency_key", name="uq_sim_attempt_org_idem"),
        Index("ix_sim_attempts_org_link", "organization_id", "payment_link_id"),
        Index("ix_sim_attempts_org_invoice", "organization_id", "invoice_id"),
        CheckConstraint("amount > 0", name="ck_sim_attempts_amount_pos"),
    )

    organization_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("organizations.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    payment_link_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("payment_links.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    invoice_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("invoices.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    customer_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("customers.id", ondelete="RESTRICT"),
        nullable=False,
    )
    payment_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("payments.id", ondelete="SET NULL"),
        nullable=True,
    )
    provider: Mapped[str] = mapped_column(
        String(32), default="simulator", server_default="simulator", nullable=False
    )
    is_simulated: Mapped[bool] = mapped_column(
        Boolean, default=True, server_default="true", nullable=False
    )
    attempt_ref: Mapped[str] = mapped_column(String(80), nullable=False)
    event_id: Mapped[str] = mapped_column(String(120), nullable=False)
    idempotency_key: Mapped[str] = mapped_column(String(128), nullable=False)
    method: Mapped[str] = mapped_column(String(32), default="upi", nullable=False)
    amount: Mapped[Decimal] = mapped_column(MONEY, nullable=False)
    currency: Mapped[str] = mapped_column(String(3), default="INR", nullable=False)
    remaining_after_payment: Mapped[Decimal | None] = mapped_column(MONEY, nullable=True)
    status: Mapped[str] = mapped_column(String(24), default="created", nullable=False)
    outcome: Mapped[str] = mapped_column(String(24), default="pending", nullable=False)
    receipt_number: Mapped[str | None] = mapped_column(String(80), nullable=True, unique=True)
    reconciliation_ref: Mapped[str | None] = mapped_column(String(120), nullable=True)
    failure_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    reconciled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    metadata_json: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)


class WebhookEvent(UUIDPrimaryKeyMixin, Base):
    __tablename__ = "webhook_events"
    __table_args__ = (
        UniqueConstraint("provider", "event_id", name="uq_webhook_events_provider_event"),
    )

    organization_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("organizations.id", ondelete="RESTRICT"),
        nullable=True,
        index=True,
    )
    provider: Mapped[str] = mapped_column(String(32), nullable=False)
    event_id: Mapped[str] = mapped_column(String(160), nullable=False)
    event_type: Mapped[str] = mapped_column(String(80), nullable=False)
    signature_valid: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    processing_status: Mapped[str] = mapped_column(String(32), default="received", nullable=False)
    payload_json: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    received_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, nullable=False
    )
    processed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


# --- AgentIQ Runs & Tool Audit Logs ---


class AgentRun(UUIDPrimaryKeyMixin, Base):
    __tablename__ = "agent_runs"
    __table_args__ = (Index("ix_agent_runs_org_created", "organization_id", "created_at"),)

    organization_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("organizations.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    user_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    conversation_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("conversations.id", ondelete="SET NULL"), nullable=True
    )
    prompt_text: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(String(32), default="completed", nullable=False)
    provider_name: Mapped[str] = mapped_column(String(48), default="none", nullable=False)
    model_name: Mapped[str | None] = mapped_column(String(80), nullable=True)
    token_usage_json: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    response_text: Mapped[str | None] = mapped_column(Text, nullable=True)
    sources_json: Mapped[list[dict[str, Any]]] = mapped_column(JSON, default=list, nullable=False)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, nullable=False
    )


class AgentToolCall(UUIDPrimaryKeyMixin, Base):
    __tablename__ = "agent_tool_calls"

    organization_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("organizations.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    agent_run_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("agent_runs.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    tool_name: Mapped[str] = mapped_column(String(80), nullable=False)
    permission_level: Mapped[str] = mapped_column(String(24), nullable=False)
    redacted_args_json: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)
    output_summary_json: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    status: Mapped[str] = mapped_column(String(24), default="executed", nullable=False)
    latency_ms: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, nullable=False
    )


# --- Public Website Demo / Contact Enquiries ---


class MarketingLead(UUIDPrimaryKeyMixin, Base):
    __tablename__ = "marketing_leads"

    name: Mapped[str] = mapped_column(String(160), nullable=False)
    business_name: Mapped[str] = mapped_column(String(200), nullable=False)
    work_email: Mapped[str] = mapped_column(String(255), nullable=False)
    phone: Mapped[str | None] = mapped_column(String(32), nullable=True)
    business_category: Mapped[str] = mapped_column(String(80), default="msme", nullable=False)
    message: Mapped[str] = mapped_column(Text, nullable=False)
    consent_given: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    email_notification_sent: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, nullable=False
    )
