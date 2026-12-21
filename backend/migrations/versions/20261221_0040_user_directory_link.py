"""users: link to a directory account (Active Directory), login with either password

Revision ID: 0040
Revises: 0039
Create Date: 2026-12-21 10:00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0040"
down_revision: str | None = "0039"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("users", sa.Column("ldap_dn", sa.String(length=1024), nullable=True))
    op.add_column("users", sa.Column("ldap_login", sa.String(length=255), nullable=True))
    op.add_column("users", sa.Column("ldap_upn", sa.String(length=320), nullable=True))
    op.create_unique_constraint(op.f("uq_users_ldap_dn"), "users", ["ldap_dn"])


def downgrade() -> None:
    op.drop_constraint(op.f("uq_users_ldap_dn"), "users", type_="unique")
    op.drop_column("users", "ldap_upn")
    op.drop_column("users", "ldap_login")
    op.drop_column("users", "ldap_dn")
