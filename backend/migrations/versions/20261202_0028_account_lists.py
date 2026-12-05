"""account lists (menu Listes); policies may target a list

Revision ID: 0028
Revises: 0027
Create Date: 2026-12-02 10:00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0028"
down_revision: str | None = "0027"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "account_lists",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("name", sa.String(length=255), nullable=False),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("created_by", sa.String(length=255), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_account_lists")),
        sa.UniqueConstraint("name", name=op.f("uq_account_lists_name")),
    )
    op.create_table(
        "account_list_members",
        sa.Column("list_id", sa.UUID(), nullable=False),
        sa.Column("account_id", sa.UUID(), nullable=False),
        sa.Column(
            "added_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["account_id"],
            ["accounts.id"],
            name=op.f("fk_account_list_members_account_id_accounts"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["list_id"],
            ["account_lists.id"],
            name=op.f("fk_account_list_members_list_id_account_lists"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("list_id", "account_id", name=op.f("pk_account_list_members")),
    )
    op.create_index("ix_account_list_members_account_id", "account_list_members", ["account_id"])
    op.drop_constraint(op.f("ck_policies_target_type"), "policies", type_="check")
    op.create_check_constraint(
        op.f("ck_policies_target_type"),
        "policies",
        "target_type IN ('account', 'accounts', 'domain', 'global', 'list')",
    )


def downgrade() -> None:
    op.execute("DELETE FROM policies WHERE target_type = 'list'")
    op.drop_constraint(op.f("ck_policies_target_type"), "policies", type_="check")
    op.create_check_constraint(
        op.f("ck_policies_target_type"),
        "policies",
        "target_type IN ('account', 'accounts', 'domain', 'global')",
    )
    op.drop_index("ix_account_list_members_account_id", table_name="account_list_members")
    op.drop_table("account_list_members")
    op.drop_table("account_lists")
