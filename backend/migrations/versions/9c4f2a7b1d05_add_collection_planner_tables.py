"""Add additive goal-based Collection Planner tables (Phase B).

Revision ID: 9c4f2a7b1d05
Revises: 8a2c4f1d9e03
Create Date: 2026-12-30 14:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "9c4f2a7b1d05"
down_revision: str | Sequence[str] | None = "8a2c4f1d9e03"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "collection_goals",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("created_by_user_id", sa.Uuid(), nullable=True),
        sa.Column("name", sa.String(length=160), nullable=False),
        sa.Column("purpose", sa.String(length=48), nullable=False, server_default="custom"),
        sa.Column("target_amount", sa.Numeric(precision=14, scale=2), nullable=False),
        sa.Column("currency", sa.String(length=3), nullable=False, server_default="INR"),
        sa.Column("deadline", sa.Date(), nullable=False),
        sa.Column(
            "opening_cash_source",
            sa.String(length=24),
            nullable=False,
            server_default="organization",
        ),
        sa.Column("opening_cash_override", sa.Numeric(precision=14, scale=2), nullable=True),
        sa.Column(
            "reserved_cash",
            sa.Numeric(precision=14, scale=2),
            nullable=False,
            server_default="0.00",
        ),
        sa.Column(
            "minimum_cash_buffer",
            sa.Numeric(precision=14, scale=2),
            nullable=False,
            server_default="0.00",
        ),
        sa.Column("linked_obligation_id", sa.Uuid(), nullable=True),
        sa.Column("strategy", sa.String(length=32), nullable=False, server_default="balanced"),
        sa.Column("excluded_customer_ids_json", sa.JSON(), nullable=False),
        sa.Column("max_customer_contacts", sa.Integer(), nullable=True),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column("status", sa.String(length=24), nullable=False, server_default="active"),
        sa.Column("active_version", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("target_amount > 0", name="ck_collection_goals_target_pos"),
        sa.CheckConstraint("reserved_cash >= 0", name="ck_collection_goals_reserved_nonneg"),
        sa.CheckConstraint("minimum_cash_buffer >= 0", name="ck_collection_goals_buffer_nonneg"),
        sa.ForeignKeyConstraint(["created_by_user_id"], ["users.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(
            ["linked_obligation_id"], ["cashflow_obligations.id"], ondelete="SET NULL"
        ),
        sa.ForeignKeyConstraint(["organization_id"], ["organizations.id"], ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_collection_goals_organization_id", "collection_goals", ["organization_id"]
    )
    op.create_index(
        "ix_collection_goals_org_status", "collection_goals", ["organization_id", "status"]
    )
    op.create_index(
        "ix_collection_goals_org_deadline", "collection_goals", ["organization_id", "deadline"]
    )

    op.create_table(
        "collection_plans",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("goal_id", sa.Uuid(), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("strategy", sa.String(length=32), nullable=False),
        sa.Column("status", sa.String(length=24), nullable=False, server_default="proposed"),
        sa.Column("is_current", sa.Boolean(), nullable=False, server_default="true"),
        sa.Column("snapshot_json", sa.JSON(), nullable=False),
        sa.Column("revision_reason", sa.Text(), nullable=True),
        sa.Column("created_by_user_id", sa.Uuid(), nullable=True),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["created_by_user_id"], ["users.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["goal_id"], ["collection_goals.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["organization_id"], ["organizations.id"], ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("goal_id", "version", name="uq_collection_plans_goal_version"),
    )
    op.create_index(
        "ix_collection_plans_organization_id", "collection_plans", ["organization_id"]
    )
    op.create_index("ix_collection_plans_goal_id", "collection_plans", ["goal_id"])
    op.create_index(
        "ix_collection_plans_org_goal", "collection_plans", ["organization_id", "goal_id"]
    )

    op.create_table(
        "collection_plan_items",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("plan_id", sa.Uuid(), nullable=False),
        sa.Column("customer_id", sa.Uuid(), nullable=False),
        sa.Column("invoice_id", sa.Uuid(), nullable=False),
        sa.Column("action_type", sa.String(length=48), nullable=False),
        sa.Column("outstanding_at_plan", sa.Numeric(precision=14, scale=2), nullable=False),
        sa.Column("requested_amount", sa.Numeric(precision=14, scale=2), nullable=False),
        sa.Column(
            "baseline_expected_before_deadline",
            sa.Numeric(precision=14, scale=2),
            nullable=False,
            server_default="0.00",
        ),
        sa.Column(
            "potentially_accelerated_amount",
            sa.Numeric(precision=14, scale=2),
            nullable=False,
            server_default="0.00",
        ),
        sa.Column("recommended_date", sa.Date(), nullable=False),
        sa.Column("ranking_score", sa.Float(), nullable=False, server_default="0"),
        sa.Column("reason_text", sa.Text(), nullable=False),
        sa.Column("restriction_flags_json", sa.JSON(), nullable=False),
        sa.Column("status", sa.String(length=24), nullable=False, server_default="proposed"),
        sa.Column("linked_task_id", sa.Uuid(), nullable=True),
        sa.Column("payload_sha256", sa.String(length=64), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("requested_amount >= 0", name="ck_plan_items_requested_nonneg"),
        sa.ForeignKeyConstraint(["customer_id"], ["customers.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["invoice_id"], ["invoices.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["linked_task_id"], ["collection_tasks.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["organization_id"], ["organizations.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["plan_id"], ["collection_plans.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_collection_plan_items_organization_id", "collection_plan_items", ["organization_id"]
    )
    op.create_index("ix_collection_plan_items_plan_id", "collection_plan_items", ["plan_id"])
    op.create_index(
        "ix_collection_plan_items_org_plan", "collection_plan_items", ["organization_id", "plan_id"]
    )

    op.create_table(
        "collection_goal_allocations",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("goal_id", sa.Uuid(), nullable=False),
        sa.Column("customer_id", sa.Uuid(), nullable=False),
        sa.Column("invoice_id", sa.Uuid(), nullable=False),
        sa.Column("allocated_amount", sa.Numeric(precision=14, scale=2), nullable=False),
        sa.Column(
            "verified_received_amount",
            sa.Numeric(precision=14, scale=2),
            nullable=False,
            server_default="0.00",
        ),
        sa.Column("status", sa.String(length=24), nullable=False, server_default="active"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("allocated_amount >= 0", name="ck_goal_alloc_nonneg"),
        sa.ForeignKeyConstraint(["customer_id"], ["customers.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["goal_id"], ["collection_goals.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["invoice_id"], ["invoices.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["organization_id"], ["organizations.id"], ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("goal_id", "invoice_id", name="uq_goal_alloc_goal_invoice"),
    )
    op.create_index(
        "ix_collection_goal_allocations_organization_id",
        "collection_goal_allocations",
        ["organization_id"],
    )
    op.create_index(
        "ix_collection_goal_allocations_goal_id", "collection_goal_allocations", ["goal_id"]
    )
    op.create_index(
        "ix_goal_alloc_org_invoice",
        "collection_goal_allocations",
        ["organization_id", "invoice_id"],
    )

    op.create_table(
        "collection_plan_revisions",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("goal_id", sa.Uuid(), nullable=False),
        sa.Column("from_version", sa.Integer(), nullable=True),
        sa.Column("to_version", sa.Integer(), nullable=False),
        sa.Column("trigger_type", sa.String(length=48), nullable=False),
        sa.Column("reason", sa.Text(), nullable=False),
        sa.Column("summary_json", sa.JSON(), nullable=False),
        sa.Column("created_by_user_id", sa.Uuid(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["created_by_user_id"], ["users.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["goal_id"], ["collection_goals.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["organization_id"], ["organizations.id"], ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_collection_plan_revisions_organization_id",
        "collection_plan_revisions",
        ["organization_id"],
    )
    op.create_index(
        "ix_collection_plan_revisions_goal_id", "collection_plan_revisions", ["goal_id"]
    )
    op.create_index(
        "ix_plan_revisions_org_goal", "collection_plan_revisions", ["organization_id", "goal_id"]
    )


def downgrade() -> None:
    op.drop_table("collection_plan_revisions")
    op.drop_table("collection_goal_allocations")
    op.drop_table("collection_plan_items")
    op.drop_table("collection_plans")
    op.drop_table("collection_goals")
