"""account actions: set or remove the e-mail signature (payload carries the signature)

Revision ID: 0032
Revises: 0031
Create Date: 2026-12-07 14:00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0032"
down_revision: str | None = "0031"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "account_actions",
        sa.Column("payload", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
    )
    op.drop_constraint(op.f("ck_account_actions_action_known"), "account_actions", type_="check")
    op.create_check_constraint(
        op.f("ck_account_actions_action_known"),
        "account_actions",
        "action IN ('lock', 'unlock', 'delete', 'quota', 'password', 'signature')",
    )


def downgrade() -> None:
    op.execute("DELETE FROM account_actions WHERE action = 'signature'")
    op.drop_constraint(op.f("ck_account_actions_action_known"), "account_actions", type_="check")
    op.create_check_constraint(
        op.f("ck_account_actions_action_known"),
        "account_actions",
        "action IN ('lock', 'unlock', 'delete', 'quota', 'password')",
    )
    op.drop_column("account_actions", "payload")
