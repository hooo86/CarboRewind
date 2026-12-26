"""firewall blocks are permanent: the expiry dates are dropped

Revision ID: 0036
Revises: 0035
Create Date: 2026-12-10 09:00:00
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0036"
down_revision: str | None = "0035"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # Expired blocks come back too: every block stays until removed by hand.
    op.execute("UPDATE firewall_blocks SET expires_at = NULL")


def downgrade() -> None:
    pass
