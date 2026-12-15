"""firewall blocks (pfBlockerNG feed); migration batches: automatic synchronisation

Revision ID: 0026
Revises: 0025
Create Date: 2026-11-30 10:00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0026"
down_revision: str | None = "0025"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "firewall_blocks",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("network", sa.String(length=64), nullable=False),
        sa.Column("reason", sa.Text(), nullable=True),
        sa.Column("created_by", sa.UUID(), nullable=True),
        sa.Column("created_by_name", sa.String(length=255), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(
            ["created_by"],
            ["users.id"],
            name=op.f("fk_firewall_blocks_created_by_users"),
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_firewall_blocks")),
        sa.UniqueConstraint("network", name=op.f("uq_firewall_blocks_network")),
    )
    op.add_column("migration_batches", sa.Column("auto_sync_minutes", sa.Integer(), nullable=True))
    op.add_column(
        "migration_batches", sa.Column("auto_sync_at", sa.DateTime(timezone=True), nullable=True)
    )
    op.create_check_constraint(
        op.f("ck_migration_batches_auto_sync_range"),
        "migration_batches",
        "auto_sync_minutes IS NULL OR auto_sync_minutes BETWEEN 15 AND 10080",
    )


def downgrade() -> None:
    op.drop_constraint(
        op.f("ck_migration_batches_auto_sync_range"), "migration_batches", type_="check"
    )
    op.drop_column("migration_batches", "auto_sync_at")
    op.drop_column("migration_batches", "auto_sync_minutes")
    op.drop_table("firewall_blocks")
