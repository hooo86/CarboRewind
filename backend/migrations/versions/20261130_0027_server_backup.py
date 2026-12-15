"""job kind 'server_backup' (encrypted backup of the CarboRewind server onto the NAS)

Revision ID: 0027
Revises: 0026
Create Date: 2026-11-30 14:00:00
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0027"
down_revision: str | None = "0026"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

KINDS = (
    "'backup', 'restore', 'config_backup', 'verify', 'purge', 'migrate', 'replicate', "
    "'archive', 'fetch', 'standby_sync'"
)


def upgrade() -> None:
    op.drop_constraint(op.f("ck_jobs_job_kind"), "jobs", type_="check")
    op.create_check_constraint(
        op.f("ck_jobs_job_kind"), "jobs", f"kind IN ({KINDS}, 'server_backup')"
    )


def downgrade() -> None:
    op.execute("DELETE FROM jobs WHERE kind = 'server_backup'")
    op.drop_constraint(op.f("ck_jobs_job_kind"), "jobs", type_="check")
    op.create_check_constraint(op.f("ck_jobs_job_kind"), "jobs", f"kind IN ({KINDS})")
