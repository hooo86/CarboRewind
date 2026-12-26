"""snapshots: "lost" when the manifest disappeared from the repository

Revision ID: 0041
Revises: 0040
Create Date: 2026-12-26 08:00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0041"
down_revision: str | None = "0040"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

STATUSES = "'complete', 'partial', 'expired'"


def upgrade() -> None:
    op.drop_constraint(op.f("ck_snapshots_snapshot_status"), "snapshots", type_="check")
    op.create_check_constraint(
        op.f("ck_snapshots_snapshot_status"), "snapshots", f"status IN ({STATUSES}, 'lost')"
    )
    op.add_column("snapshots", sa.Column("lost_from", sa.String(length=32), nullable=True))
    op.create_check_constraint(
        op.f("ck_snapshots_snapshot_lost_from"), "snapshots", f"lost_from IN ({STATUSES}, 'lost')"
    )


def downgrade() -> None:
    op.execute(
        "UPDATE snapshots SET status = coalesce(lost_from, 'complete') WHERE status = 'lost'"
    )
    op.drop_constraint(op.f("ck_snapshots_snapshot_lost_from"), "snapshots", type_="check")
    op.drop_column("snapshots", "lost_from")
    op.drop_constraint(op.f("ck_snapshots_snapshot_status"), "snapshots", type_="check")
    op.create_check_constraint(
        op.f("ck_snapshots_snapshot_status"), "snapshots", f"status IN ({STATUSES})"
    )
