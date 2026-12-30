"""add phase E order assessment and assistant tables

Revision ID: e5f2a9c4b308
Revises: d4a1e8c3f207
Create Date: 2026-12-30 16:25:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "e5f2a9c4b308"
down_revision: str | Sequence[str] | None = "d4a1e8c3f207"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "order_assessments",
        sa.Column("id", sa.Uuid(), primary_key=True, nullable=False),
        sa.Column(
            "organization_id",
            sa.Uuid(),
            sa.ForeignKey("organizations.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column(
            "customer_id",
            sa.Uuid(),
            sa.ForeignKey("customers.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("customer_name_snapshot", sa.String(200), nullable=False),
        sa.Column("order_reference", sa.String(80), nullable=True),
        sa.Column("currency", sa.String(3), nullable=False, server_default="INR"),
        sa.Column("proposed_order_amount", sa.Numeric(14, 2), nullable=False),
        sa.Column("advance_amount", sa.Numeric(14, 2), nullable=False, server_default="0.00"),
        sa.Column("advance_pct", sa.Numeric(5, 2), nullable=False, server_default="0.00"),
        sa.Column("proposed_payment_terms_days", sa.Integer(), nullable=False, server_default="30"),
        sa.Column("expected_delivery_date", sa.Date(), nullable=False),
        sa.Column("expected_invoice_date", sa.Date(), nullable=True),
        sa.Column("estimated_fulfilment_cost", sa.Numeric(14, 2), nullable=True),
        sa.Column("fulfilment_cost_date", sa.Date(), nullable=True),
        sa.Column("transportation_cost", sa.Numeric(14, 2), nullable=True),
        sa.Column("exposure_limit_amount", sa.Numeric(14, 2), nullable=True),
        sa.Column("minimum_cash_buffer", sa.Numeric(14, 2), nullable=True),
        sa.Column("current_outstanding", sa.Numeric(14, 2), nullable=False, server_default="0.00"),
        sa.Column("current_overdue", sa.Numeric(14, 2), nullable=False, server_default="0.00"),
        sa.Column("combined_exposure", sa.Numeric(14, 2), nullable=False),
        sa.Column("minimum_required_advance", sa.Numeric(14, 2), nullable=True),
        sa.Column(
            "assessment_category",
            sa.String(48),
            nullable=False,
            server_default="within_usual_terms",
        ),
        sa.Column("summary_json", sa.JSON(), nullable=False),
        sa.Column("scenarios_json", sa.JSON(), nullable=False),
        sa.Column("evidence_json", sa.JSON(), nullable=False),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column("status", sa.String(24), nullable=False, server_default="saved"),
        sa.Column(
            "created_by_user_id",
            sa.Uuid(),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("proposed_order_amount > 0", name="ck_order_assess_amt_pos"),
        sa.CheckConstraint("advance_amount >= 0", name="ck_order_assess_adv_nonneg"),
    )
    op.create_index(
        "ix_order_assess_org_customer", "order_assessments", ["organization_id", "customer_id"]
    )
    op.create_index(
        "ix_order_assess_org_created", "order_assessments", ["organization_id", "created_at"]
    )

    op.create_table(
        "assistant_conversations",
        sa.Column("id", sa.Uuid(), primary_key=True, nullable=False),
        sa.Column(
            "organization_id",
            sa.Uuid(),
            sa.ForeignKey("organizations.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column(
            "user_id",
            sa.Uuid(),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("title", sa.String(160), nullable=False, server_default="New conversation"),
        sa.Column("context_json", sa.JSON(), nullable=False),
        sa.Column("is_archived", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("last_message_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index(
        "ix_asst_conv_org_user",
        "assistant_conversations",
        ["organization_id", "user_id", "last_message_at"],
    )

    op.create_table(
        "assistant_messages",
        sa.Column("id", sa.Uuid(), primary_key=True, nullable=False),
        sa.Column(
            "organization_id",
            sa.Uuid(),
            sa.ForeignKey("organizations.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column(
            "conversation_id",
            sa.Uuid(),
            sa.ForeignKey("assistant_conversations.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("role", sa.String(16), nullable=False),
        sa.Column("content", sa.Text(), nullable=False),
        sa.Column("response_type", sa.String(48), nullable=False, server_default="text"),
        sa.Column("structured_json", sa.JSON(), nullable=True),
        sa.Column(
            "provider_name", sa.String(48), nullable=False, server_default="deterministic_tools"
        ),
        sa.Column("model_name", sa.String(80), nullable=True),
        sa.Column("data_as_of", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index(
        "ix_asst_msg_org_conv_created",
        "assistant_messages",
        ["organization_id", "conversation_id", "created_at"],
    )

    op.create_table(
        "assistant_action_proposals",
        sa.Column("id", sa.Uuid(), primary_key=True, nullable=False),
        sa.Column(
            "organization_id",
            sa.Uuid(),
            sa.ForeignKey("organizations.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column(
            "user_id",
            sa.Uuid(),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "conversation_id",
            sa.Uuid(),
            sa.ForeignKey("assistant_conversations.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("action_type", sa.String(64), nullable=False),
        sa.Column("preview_title", sa.String(180), nullable=False),
        sa.Column("preview_summary", sa.Text(), nullable=False),
        sa.Column("payload_json", sa.JSON(), nullable=False),
        sa.Column("payload_sha256", sa.String(64), nullable=False),
        sa.Column("risk_level", sa.String(16), nullable=False, server_default="medium"),
        sa.Column("status", sa.String(24), nullable=False, server_default="pending"),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("confirmed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("result_json", sa.JSON(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index(
        "ix_asst_action_org_user_status",
        "assistant_action_proposals",
        ["organization_id", "user_id", "status"],
    )

    op.create_table(
        "assistant_tool_executions",
        sa.Column("id", sa.Uuid(), primary_key=True, nullable=False),
        sa.Column(
            "organization_id",
            sa.Uuid(),
            sa.ForeignKey("organizations.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column(
            "user_id",
            sa.Uuid(),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "conversation_id",
            sa.Uuid(),
            sa.ForeignKey("assistant_conversations.id", ondelete="CASCADE"),
            nullable=True,
        ),
        sa.Column("tool_name", sa.String(80), nullable=False),
        sa.Column("permission_level", sa.String(24), nullable=False, server_default="read"),
        sa.Column("redacted_args_json", sa.JSON(), nullable=False),
        sa.Column("output_summary_json", sa.JSON(), nullable=True),
        sa.Column("status", sa.String(24), nullable=False, server_default="executed"),
        sa.Column("latency_ms", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index(
        "ix_asst_tool_org_conv", "assistant_tool_executions", ["organization_id", "conversation_id"]
    )


def downgrade() -> None:
    op.drop_table("assistant_tool_executions")
    op.drop_table("assistant_action_proposals")
    op.drop_table("assistant_messages")
    op.drop_table("assistant_conversations")
    op.drop_table("order_assessments")
