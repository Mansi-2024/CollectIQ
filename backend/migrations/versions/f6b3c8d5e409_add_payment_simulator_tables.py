"""add payment simulator columns and simulated_payment_attempts table

Revision ID: f6b3c8d5e409
Revises: e5f2a9c4b308
Create Date: 2026-12-30 19:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "f6b3c8d5e409"
down_revision: str | Sequence[str] | None = "e5f2a9c4b308"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "payments",
        sa.Column("is_simulated", sa.Boolean(), nullable=False, server_default=sa.text("false")),
    )
    op.add_column(
        "payments",
        sa.Column("simulation_reference", sa.String(length=120), nullable=True),
    )

    op.add_column(
        "payment_links",
        sa.Column("is_simulated", sa.Boolean(), nullable=False, server_default=sa.text("false")),
    )
    op.add_column(
        "payment_links",
        sa.Column("checkout_token_hash", sa.String(length=64), nullable=True),
    )
    op.add_column(
        "payment_links",
        sa.Column(
            "allow_partial_payments",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("false"),
        ),
    )
    op.add_column(
        "payment_links",
        sa.Column("paid_amount", sa.Numeric(14, 2), nullable=False, server_default="0.00"),
    )
    op.add_column(
        "payment_links",
        sa.Column("description", sa.Text(), nullable=True),
    )
    op.add_column(
        "payment_links",
        sa.Column("last_outcome", sa.String(length=32), nullable=True),
    )
    op.add_column(
        "payment_links",
        sa.Column("receipt_number", sa.String(length=80), nullable=True),
    )
    op.create_index(
        "ix_payment_links_checkout_token_hash",
        "payment_links",
        ["checkout_token_hash"],
        unique=True,
    )

    op.create_table(
        "simulated_payment_attempts",
        sa.Column("id", sa.Uuid(), primary_key=True, nullable=False),
        sa.Column(
            "organization_id",
            sa.Uuid(),
            sa.ForeignKey("organizations.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column(
            "payment_link_id",
            sa.Uuid(),
            sa.ForeignKey("payment_links.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column(
            "invoice_id",
            sa.Uuid(),
            sa.ForeignKey("invoices.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column(
            "customer_id",
            sa.Uuid(),
            sa.ForeignKey("customers.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column(
            "payment_id",
            sa.Uuid(),
            sa.ForeignKey("payments.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column(
            "provider",
            sa.String(length=32),
            nullable=False,
            server_default="simulator",
        ),
        sa.Column(
            "is_simulated",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("true"),
        ),
        sa.Column("attempt_ref", sa.String(length=80), nullable=False),
        sa.Column("event_id", sa.String(length=120), nullable=False),
        sa.Column("idempotency_key", sa.String(length=128), nullable=False),
        sa.Column("method", sa.String(length=32), nullable=False, server_default="upi"),
        sa.Column("amount", sa.Numeric(14, 2), nullable=False),
        sa.Column("currency", sa.String(length=3), nullable=False, server_default="INR"),
        sa.Column("remaining_after_payment", sa.Numeric(14, 2), nullable=True),
        sa.Column("status", sa.String(length=24), nullable=False, server_default="created"),
        sa.Column("outcome", sa.String(length=24), nullable=False, server_default="pending"),
        sa.Column("receipt_number", sa.String(length=80), nullable=True),
        sa.Column("reconciliation_ref", sa.String(length=120), nullable=True),
        sa.Column("failure_reason", sa.Text(), nullable=True),
        sa.Column("reconciled_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("metadata_json", sa.JSON(), nullable=False, server_default="{}"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("amount > 0", name="ck_sim_attempts_amount_pos"),
        sa.UniqueConstraint("event_id", name="uq_sim_attempt_event_id"),
        sa.UniqueConstraint("attempt_ref", name="uq_sim_attempt_ref"),
        sa.UniqueConstraint("organization_id", "idempotency_key", name="uq_sim_attempt_org_idem"),
        sa.UniqueConstraint("receipt_number", name="uq_sim_attempts_receipt_number"),
    )
    op.create_index(
        "ix_simulated_payment_attempts_organization_id",
        "simulated_payment_attempts",
        ["organization_id"],
    )
    op.create_index(
        "ix_simulated_payment_attempts_payment_link_id",
        "simulated_payment_attempts",
        ["payment_link_id"],
    )
    op.create_index(
        "ix_simulated_payment_attempts_invoice_id",
        "simulated_payment_attempts",
        ["invoice_id"],
    )
    op.create_index(
        "ix_sim_attempts_org_link",
        "simulated_payment_attempts",
        ["organization_id", "payment_link_id"],
    )
    op.create_index(
        "ix_sim_attempts_org_invoice",
        "simulated_payment_attempts",
        ["organization_id", "invoice_id"],
    )


def downgrade() -> None:
    op.drop_index("ix_sim_attempts_org_invoice", table_name="simulated_payment_attempts")
    op.drop_index("ix_sim_attempts_org_link", table_name="simulated_payment_attempts")
    op.drop_index(
        "ix_simulated_payment_attempts_invoice_id", table_name="simulated_payment_attempts"
    )
    op.drop_index(
        "ix_simulated_payment_attempts_payment_link_id", table_name="simulated_payment_attempts"
    )
    op.drop_index(
        "ix_simulated_payment_attempts_organization_id", table_name="simulated_payment_attempts"
    )
    op.drop_table("simulated_payment_attempts")

    op.drop_index("ix_payment_links_checkout_token_hash", table_name="payment_links")
    op.drop_column("payment_links", "receipt_number")
    op.drop_column("payment_links", "last_outcome")
    op.drop_column("payment_links", "description")
    op.drop_column("payment_links", "paid_amount")
    op.drop_column("payment_links", "allow_partial_payments")
    op.drop_column("payment_links", "checkout_token_hash")
    op.drop_column("payment_links", "is_simulated")

    op.drop_column("payments", "simulation_reference")
    op.drop_column("payments", "is_simulated")
