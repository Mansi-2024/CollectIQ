"""add dispute resolution tables and columns

Revision ID: d4a1e8c3f207
Revises: 9c4f2a7b1d05
Create Date: 2026-12-30 16:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "d4a1e8c3f207"
down_revision: str | Sequence[str] | None = "9c4f2a7b1d05"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # Additive nullable/defaulted columns on existing disputes table
    with op.batch_alter_table("disputes") as batch_op:
        batch_op.add_column(sa.Column("dispute_categories_json", sa.JSON(), nullable=True))
        batch_op.add_column(
            sa.Column("confirmed_disputed_amount", sa.Numeric(14, 2), nullable=True)
        )
        batch_op.add_column(
            sa.Column("eligible_collection_amount", sa.Numeric(14, 2), nullable=True)
        )
        batch_op.add_column(sa.Column("disputed_quantity", sa.Numeric(12, 3), nullable=True))
        batch_op.add_column(sa.Column("requested_resolution", sa.String(64), nullable=True))
        batch_op.add_column(sa.Column("calculation_basis", sa.String(48), nullable=True))
        batch_op.add_column(sa.Column("calculation_summary_json", sa.JSON(), nullable=True))
        batch_op.add_column(
            sa.Column("source_channel", sa.String(32), nullable=False, server_default="manual")
        )
        batch_op.add_column(
            sa.Column(
                "partial_recovery_authorized",
                sa.Boolean(),
                nullable=False,
                server_default=sa.text("false"),
            )
        )
        batch_op.add_column(
            sa.Column("partial_recovery_authorized_amount", sa.Numeric(14, 2), nullable=True)
        )
        batch_op.add_column(
            sa.Column("partial_recovery_authorized_by_user_id", sa.Uuid(), nullable=True)
        )
        batch_op.add_column(
            sa.Column("partial_recovery_authorized_at", sa.DateTime(timezone=True), nullable=True)
        )
        batch_op.add_column(
            sa.Column(
                "is_customer_visible",
                sa.Boolean(),
                nullable=False,
                server_default=sa.text("true"),
            )
        )
        batch_op.add_column(
            sa.Column("reopened_count", sa.Integer(), nullable=False, server_default="0")
        )
        batch_op.add_column(
            sa.Column("last_activity_at", sa.DateTime(timezone=True), nullable=True)
        )
        batch_op.add_column(sa.Column("version", sa.Integer(), nullable=False, server_default="1"))
        batch_op.create_foreign_key(
            "fk_disputes_partial_auth_user",
            "users",
            ["partial_recovery_authorized_by_user_id"],
            ["id"],
            ondelete="SET NULL",
        )

    op.create_table(
        "invoice_line_items",
        sa.Column("id", sa.Uuid(), primary_key=True, nullable=False),
        sa.Column(
            "organization_id",
            sa.Uuid(),
            sa.ForeignKey("organizations.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column(
            "invoice_id",
            sa.Uuid(),
            sa.ForeignKey("invoices.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("line_number", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("description", sa.String(240), nullable=False),
        sa.Column("quantity", sa.Numeric(12, 3), nullable=False),
        sa.Column("unit", sa.String(24), nullable=False, server_default="pcs"),
        sa.Column("unit_price", sa.Numeric(14, 2), nullable=False),
        sa.Column("discount_pct", sa.Numeric(5, 2), nullable=False, server_default="0.00"),
        sa.Column("discount_amount", sa.Numeric(14, 2), nullable=False, server_default="0.00"),
        sa.Column("tax_rate_pct", sa.Numeric(5, 2), nullable=False, server_default="0.00"),
        sa.Column("tax_amount", sa.Numeric(14, 2), nullable=False, server_default="0.00"),
        sa.Column("final_line_amount", sa.Numeric(14, 2), nullable=False),
        sa.Column("delivered_quantity", sa.Numeric(12, 3), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("organization_id", "invoice_id", "line_number", name="uq_inv_line_num"),
        sa.CheckConstraint("quantity > 0", name="ck_inv_line_qty_pos"),
        sa.CheckConstraint("unit_price >= 0", name="ck_inv_line_unit_price_nonneg"),
        sa.CheckConstraint("discount_amount >= 0", name="ck_inv_line_discount_nonneg"),
        sa.CheckConstraint("tax_amount >= 0", name="ck_inv_line_tax_nonneg"),
        sa.CheckConstraint("final_line_amount >= 0", name="ck_inv_line_final_nonneg"),
    )
    op.create_index(
        "ix_inv_lines_org_invoice", "invoice_line_items", ["organization_id", "invoice_id"]
    )

    op.create_table(
        "dispute_line_allocations",
        sa.Column("id", sa.Uuid(), primary_key=True, nullable=False),
        sa.Column(
            "organization_id",
            sa.Uuid(),
            sa.ForeignKey("organizations.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column(
            "dispute_id",
            sa.Uuid(),
            sa.ForeignKey("disputes.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "invoice_id",
            sa.Uuid(),
            sa.ForeignKey("invoices.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column(
            "invoice_line_item_id",
            sa.Uuid(),
            sa.ForeignKey("invoice_line_items.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("disputed_quantity", sa.Numeric(12, 3), nullable=True),
        sa.Column("claimed_unit_price", sa.Numeric(14, 2), nullable=True),
        sa.Column("claimed_amount", sa.Numeric(14, 2), nullable=True),
        sa.Column("confirmed_amount", sa.Numeric(14, 2), nullable=True),
        sa.Column(
            "allocation_basis", sa.String(48), nullable=False, server_default="manual_amount"
        ),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column("status", sa.String(24), nullable=False, server_default="active"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "disputed_quantity IS NULL OR disputed_quantity >= 0",
            name="ck_disp_alloc_qty_nonneg",
        ),
        sa.CheckConstraint(
            "claimed_amount IS NULL OR claimed_amount >= 0",
            name="ck_disp_alloc_claimed_nonneg",
        ),
        sa.CheckConstraint(
            "confirmed_amount IS NULL OR confirmed_amount >= 0",
            name="ck_disp_alloc_confirmed_nonneg",
        ),
    )
    op.create_index(
        "ix_disp_alloc_org_dispute", "dispute_line_allocations", ["organization_id", "dispute_id"]
    )
    op.create_index(
        "ix_disp_alloc_org_invoice", "dispute_line_allocations", ["organization_id", "invoice_id"]
    )
    op.create_index(
        "ix_disp_alloc_line_status",
        "dispute_line_allocations",
        ["invoice_line_item_id", "status"],
    )

    op.create_table(
        "dispute_evidence",
        sa.Column("id", sa.Uuid(), primary_key=True, nullable=False),
        sa.Column(
            "organization_id",
            sa.Uuid(),
            sa.ForeignKey("organizations.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column(
            "dispute_id",
            sa.Uuid(),
            sa.ForeignKey("disputes.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "invoice_id",
            sa.Uuid(),
            sa.ForeignKey("invoices.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("checklist_key", sa.String(64), nullable=False, server_default="other"),
        sa.Column("original_filename", sa.String(255), nullable=False),
        sa.Column("storage_key", sa.String(255), nullable=False, unique=True),
        sa.Column("storage_backend", sa.String(32), nullable=False, server_default="local_private"),
        sa.Column("mime_type", sa.String(100), nullable=False),
        sa.Column("file_size_bytes", sa.Integer(), nullable=False),
        sa.Column("sha256_hash", sa.String(64), nullable=False),
        sa.Column("uploaded_by_type", sa.String(24), nullable=False, server_default="user"),
        sa.Column(
            "uploaded_by_user_id",
            sa.Uuid(),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column(
            "is_customer_visible",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("true"),
        ),
        sa.Column(
            "is_synthetic",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("false"),
        ),
        sa.Column("status", sa.String(24), nullable=False, server_default="active"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("file_size_bytes >= 0", name="ck_disp_ev_size_nonneg"),
    )
    op.create_index("ix_disp_ev_org_dispute", "dispute_evidence", ["organization_id", "dispute_id"])
    op.create_index(
        "ix_disp_ev_org_sha",
        "dispute_evidence",
        ["organization_id", "dispute_id", "sha256_hash"],
    )

    op.create_table(
        "dispute_events",
        sa.Column("id", sa.Uuid(), primary_key=True, nullable=False),
        sa.Column(
            "organization_id",
            sa.Uuid(),
            sa.ForeignKey("organizations.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column(
            "dispute_id",
            sa.Uuid(),
            sa.ForeignKey("disputes.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("actor_type", sa.String(24), nullable=False, server_default="user"),
        sa.Column(
            "actor_id",
            sa.Uuid(),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("actor_name", sa.String(160), nullable=True),
        sa.Column("source", sa.String(48), nullable=False, server_default="workspace"),
        sa.Column("event_type", sa.String(64), nullable=False),
        sa.Column("from_status", sa.String(32), nullable=True),
        sa.Column("to_status", sa.String(32), nullable=True),
        sa.Column("amount", sa.Numeric(14, 2), nullable=True),
        sa.Column("summary", sa.Text(), nullable=False),
        sa.Column("details_json", sa.JSON(), nullable=True),
        sa.Column(
            "is_customer_visible",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("false"),
        ),
        sa.Column(
            "approval_request_id",
            sa.Uuid(),
            sa.ForeignKey("approval_requests.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index(
        "ix_disp_events_org_dispute_created",
        "dispute_events",
        ["organization_id", "dispute_id", "created_at"],
    )

    op.create_table(
        "dispute_resolution_proposals",
        sa.Column("id", sa.Uuid(), primary_key=True, nullable=False),
        sa.Column(
            "organization_id",
            sa.Uuid(),
            sa.ForeignKey("organizations.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column(
            "dispute_id",
            sa.Uuid(),
            sa.ForeignKey("disputes.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("option_type", sa.String(64), nullable=False),
        sa.Column("title", sa.String(180), nullable=False),
        sa.Column("proposed_immediate_payment", sa.Numeric(14, 2), nullable=True),
        sa.Column("estimated_replacement_cost", sa.Numeric(14, 2), nullable=True),
        sa.Column("estimated_transport_cost", sa.Numeric(14, 2), nullable=True),
        sa.Column("estimated_inspection_cost", sa.Numeric(14, 2), nullable=True),
        sa.Column("proposed_adjustment_amount", sa.Numeric(14, 2), nullable=True),
        sa.Column("expected_resolution_date", sa.Date(), nullable=True),
        sa.Column("customer_agreed_payment_date", sa.Date(), nullable=True),
        sa.Column("rationale", sa.Text(), nullable=True),
        sa.Column("assumptions_json", sa.JSON(), nullable=True),
        sa.Column(
            "approval_request_id",
            sa.Uuid(),
            sa.ForeignKey("approval_requests.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("status", sa.String(32), nullable=False, server_default="draft"),
        sa.Column("customer_response_note", sa.Text(), nullable=True),
        sa.Column(
            "is_customer_visible",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("false"),
        ),
        sa.Column("version", sa.Integer(), nullable=False, server_default="1"),
        sa.Column(
            "created_by_user_id",
            sa.Uuid(),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index(
        "ix_disp_prop_org_dispute",
        "dispute_resolution_proposals",
        ["organization_id", "dispute_id"],
    )

    op.create_table(
        "dispute_communications",
        sa.Column("id", sa.Uuid(), primary_key=True, nullable=False),
        sa.Column(
            "organization_id",
            sa.Uuid(),
            sa.ForeignKey("organizations.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column(
            "dispute_id",
            sa.Uuid(),
            sa.ForeignKey("disputes.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("language", sa.String(24), nullable=False, server_default="english"),
        sa.Column("tone", sa.String(32), nullable=False, server_default="professional"),
        sa.Column("subject", sa.String(200), nullable=True),
        sa.Column("body_text", sa.Text(), nullable=False),
        sa.Column("provider_name", sa.String(48), nullable=False, server_default="manual"),
        sa.Column("model_name", sa.String(80), nullable=True),
        sa.Column(
            "approval_request_id",
            sa.Uuid(),
            sa.ForeignKey("approval_requests.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("payload_sha256", sa.String(64), nullable=False),
        sa.Column("status", sa.String(32), nullable=False, server_default="draft"),
        sa.Column(
            "created_by_user_id",
            sa.Uuid(),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index(
        "ix_disp_comm_org_dispute",
        "dispute_communications",
        ["organization_id", "dispute_id"],
    )


def downgrade() -> None:
    op.drop_table("dispute_communications")
    op.drop_table("dispute_resolution_proposals")
    op.drop_table("dispute_events")
    op.drop_table("dispute_evidence")
    op.drop_table("dispute_line_allocations")
    op.drop_table("invoice_line_items")
    with op.batch_alter_table("disputes") as batch_op:
        batch_op.drop_constraint("fk_disputes_partial_auth_user", type_="foreignkey")
        batch_op.drop_column("version")
        batch_op.drop_column("last_activity_at")
        batch_op.drop_column("reopened_count")
        batch_op.drop_column("is_customer_visible")
        batch_op.drop_column("partial_recovery_authorized_at")
        batch_op.drop_column("partial_recovery_authorized_by_user_id")
        batch_op.drop_column("partial_recovery_authorized_amount")
        batch_op.drop_column("partial_recovery_authorized")
        batch_op.drop_column("source_channel")
        batch_op.drop_column("calculation_summary_json")
        batch_op.drop_column("calculation_basis")
        batch_op.drop_column("requested_resolution")
        batch_op.drop_column("disputed_quantity")
        batch_op.drop_column("eligible_collection_amount")
        batch_op.drop_column("confirmed_disputed_amount")
        batch_op.drop_column("dispute_categories_json")
