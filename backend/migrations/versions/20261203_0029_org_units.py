"""structures of the organisation (DG, DR, units, antennas); accounts.org_unit_id

Revision ID: 0029
Revises: 0028
Create Date: 2026-12-03 15:00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0029"
down_revision: str | None = "0028"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "org_units",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("code", sa.String(length=64), nullable=False),
        sa.Column("name", sa.String(length=255), nullable=False),
        sa.Column("kind", sa.String(length=16), server_default=sa.text("'other'"), nullable=False),
        sa.Column("parent_id", sa.UUID(), nullable=True),
        sa.Column("external_id", sa.String(length=255), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "kind IN ('dg', 'dr', 'unit', 'antenna', 'other')",
            name=op.f("ck_org_units_kind_known"),
        ),
        sa.CheckConstraint(
            "parent_id IS NULL OR parent_id <> id", name=op.f("ck_org_units_not_own_parent")
        ),
        sa.ForeignKeyConstraint(
            ["parent_id"],
            ["org_units.id"],
            name=op.f("fk_org_units_parent_id_org_units"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_org_units")),
        sa.UniqueConstraint("code", name=op.f("uq_org_units_code")),
    )
    op.create_index("ix_org_units_parent_id", "org_units", ["parent_id"])
    op.add_column("accounts", sa.Column("org_unit_id", sa.UUID(), nullable=True))
    op.create_foreign_key(
        op.f("fk_accounts_org_unit_id_org_units"),
        "accounts",
        "org_units",
        ["org_unit_id"],
        ["id"],
        ondelete="SET NULL",
    )
    op.create_index("ix_accounts_org_unit_id", "accounts", ["org_unit_id"])


def downgrade() -> None:
    op.drop_index("ix_accounts_org_unit_id", table_name="accounts")
    op.drop_constraint(op.f("fk_accounts_org_unit_id_org_units"), "accounts", type_="foreignkey")
    op.drop_column("accounts", "org_unit_id")
    op.drop_index("ix_org_units_parent_id", table_name="org_units")
    op.drop_table("org_units")
