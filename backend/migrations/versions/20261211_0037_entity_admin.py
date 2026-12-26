"""entity administrators: a role limited to one structure, and mailbox creation

Revision ID: 0037
Revises: 0036
Create Date: 2026-12-11 09:00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0037"
down_revision: str | None = "0036"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

ROLES = ("super_admin", "domain_admin", "restore_operator", "viewer")
ACTIONS = ("lock", "unlock", "delete", "quota", "password", "signature")


def _in(column: str, values: Sequence[str]) -> str:
    return f"{column} IN ({', '.join(repr(v) for v in values)})"


def upgrade() -> None:
    op.add_column("role_assignments", sa.Column("org_unit_id", sa.UUID(), nullable=True))
    op.create_foreign_key(
        op.f("fk_role_assignments_org_unit_id_org_units"),
        "role_assignments",
        "org_units",
        ["org_unit_id"],
        ["id"],
        ondelete="CASCADE",
    )
    op.drop_constraint(op.f("ck_role_assignments_role"), "role_assignments", type_="check")
    op.create_check_constraint(
        op.f("ck_role_assignments_role"), "role_assignments", _in("role", (*ROLES, "entity_admin"))
    )
    op.create_check_constraint(
        op.f("ck_role_assignments_entity_scope"),
        "role_assignments",
        "(role = 'entity_admin') = (org_unit_id IS NOT NULL) AND "
        "(org_unit_id IS NULL OR domain_id IS NULL)",
    )
    op.drop_constraint("uq_role_assignments_grant", "role_assignments", type_="unique")
    op.create_unique_constraint(
        "uq_role_assignments_grant",
        "role_assignments",
        ["user_id", "role", "domain_id", "org_unit_id"],
        postgresql_nulls_not_distinct=True,
    )
    op.drop_constraint(op.f("ck_account_actions_action_known"), "account_actions", type_="check")
    op.create_check_constraint(
        op.f("ck_account_actions_action_known"),
        "account_actions",
        _in("action", (*ACTIONS, "create")),
    )


def downgrade() -> None:
    op.execute("DELETE FROM account_actions WHERE action = 'create'")
    op.drop_constraint(op.f("ck_account_actions_action_known"), "account_actions", type_="check")
    op.create_check_constraint(
        op.f("ck_account_actions_action_known"), "account_actions", _in("action", ACTIONS)
    )
    op.execute("DELETE FROM role_assignments WHERE role = 'entity_admin'")
    op.drop_constraint("uq_role_assignments_grant", "role_assignments", type_="unique")
    op.create_unique_constraint(
        "uq_role_assignments_grant",
        "role_assignments",
        ["user_id", "role", "domain_id"],
        postgresql_nulls_not_distinct=True,
    )
    op.drop_constraint(op.f("ck_role_assignments_entity_scope"), "role_assignments", type_="check")
    op.drop_constraint(op.f("ck_role_assignments_role"), "role_assignments", type_="check")
    op.create_check_constraint(
        op.f("ck_role_assignments_role"), "role_assignments", _in("role", ROLES)
    )
    op.drop_constraint(
        op.f("fk_role_assignments_org_unit_id_org_units"), "role_assignments", type_="foreignkey"
    )
    op.drop_column("role_assignments", "org_unit_id")
