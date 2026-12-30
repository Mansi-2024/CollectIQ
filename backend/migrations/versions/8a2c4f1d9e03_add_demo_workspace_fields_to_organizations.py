"""add demo workspace fields to organizations

Revision ID: 8a2c4f1d9e03
Revises: 304e595a8fea
Create Date: 2026-12-29 23:05:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "8a2c4f1d9e03"
down_revision: str | None = "304e595a8fea"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "organizations",
        sa.Column(
            "is_demo",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("false"),
        ),
    )
    op.add_column(
        "organizations",
        sa.Column("demo_key", sa.String(length=80), nullable=True),
    )
    op.add_column(
        "organizations",
        sa.Column("demo_owner_user_id", sa.Uuid(as_uuid=True), nullable=True),
    )
    op.add_column(
        "organizations",
        sa.Column("available_cash", sa.Numeric(precision=14, scale=2), nullable=True),
    )
    op.create_index("ix_organizations_is_demo", "organizations", ["is_demo"], unique=False)
    op.create_index("ix_organizations_demo_key", "organizations", ["demo_key"], unique=False)
    op.create_index(
        "ix_organizations_demo_owner_user_id",
        "organizations",
        ["demo_owner_user_id"],
        unique=False,
    )
    op.create_foreign_key(
        "fk_organizations_demo_owner_user_id_users",
        "organizations",
        "users",
        ["demo_owner_user_id"],
        ["id"],
        ondelete="SET NULL",
    )


def downgrade() -> None:
    op.drop_constraint(
        "fk_organizations_demo_owner_user_id_users",
        "organizations",
        type_="foreignkey",
    )
    op.drop_index("ix_organizations_demo_owner_user_id", table_name="organizations")
    op.drop_index("ix_organizations_demo_key", table_name="organizations")
    op.drop_index("ix_organizations_is_demo", table_name="organizations")
    op.drop_column("organizations", "available_cash")
    op.drop_column("organizations", "demo_owner_user_id")
    op.drop_column("organizations", "demo_key")
    op.drop_column("organizations", "is_demo")
