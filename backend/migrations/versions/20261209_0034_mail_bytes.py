"""mail statistics: bytes sent, messages and bytes delivered (storage forecast)

Revision ID: 0034
Revises: 0033
Create Date: 2026-12-09 10:00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0034"
down_revision: str | None = "0033"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    zero = sa.text("0")
    op.add_column(
        "mail_stats", sa.Column("sent_bytes", sa.BigInteger(), server_default=zero, nullable=False)
    )
    op.add_column(
        "mail_stats",
        sa.Column("received_messages", sa.Integer(), server_default=zero, nullable=False),
    )
    op.add_column(
        "mail_stats",
        sa.Column("received_bytes", sa.BigInteger(), server_default=zero, nullable=False),
    )


def downgrade() -> None:
    op.drop_column("mail_stats", "received_bytes")
    op.drop_column("mail_stats", "received_messages")
    op.drop_column("mail_stats", "sent_bytes")
