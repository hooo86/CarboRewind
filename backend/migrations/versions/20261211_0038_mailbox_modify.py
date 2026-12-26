"""account actions: modify a mailbox (name, profile, class of service, language)

Revision ID: 0038
Revises: 0037
Create Date: 2026-12-11 15:00:00
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0038"
down_revision: str | None = "0037"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

ACTIONS = ("lock", "unlock", "delete", "quota", "password", "signature", "create")


def _check(actions: Sequence[str]) -> None:
    op.drop_constraint(op.f("ck_account_actions_action_known"), "account_actions", type_="check")
    op.create_check_constraint(
        op.f("ck_account_actions_action_known"),
        "account_actions",
        f"action IN ({', '.join(repr(a) for a in actions)})",
    )


def upgrade() -> None:
    _check((*ACTIONS, "modify"))


def downgrade() -> None:
    op.execute("DELETE FROM account_actions WHERE action = 'modify'")
    _check(ACTIONS)
