"""agents: address the agent last called from (SSH target of Mise à jour Carbonio)

Revision ID: 0035
Revises: 0034
Create Date: 2026-12-09 16:00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0035"
down_revision: str | None = "0034"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("agents", sa.Column("last_ip", sa.String(45), nullable=True))


def downgrade() -> None:
    op.drop_column("agents", "last_ip")
