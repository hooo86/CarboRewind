"""account actions: close an account (Désactiver: zimbraAccountStatus closed)

Revision ID: 0039
Revises: 0038
Create Date: 2026-12-12 10:00:00
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0039"
down_revision: str | None = "0038"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

ACTIONS = ("lock", "unlock", "delete", "quota", "password", "signature", "create", "modify")


def _check(actions: Sequence[str]) -> None:
    op.drop_constraint(op.f("ck_account_actions_action_known"), "account_actions", type_="check")
    op.create_check_constraint(
        op.f("ck_account_actions_action_known"),
        "account_actions",
        f"action IN ({', '.join(repr(a) for a in actions)})",
    )


def upgrade() -> None:
    _check((*ACTIONS, "close"))


def downgrade() -> None:
    op.execute("DELETE FROM account_actions WHERE action = 'close'")
    _check(ACTIONS)
