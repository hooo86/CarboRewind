"""Failed jobs that still need attention, for the figures and lists of the interface.

A backup or a standby replay is repeated: once a later one of the same account succeeded,
the failure is *recovered* and no longer counted. Any other kind (restore, migration…) stays
a failure until someone deals with it: a later success may be about something else.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy import ColumnElement, and_, exists, func
from sqlalchemy.orm import aliased

from .db.models import Job, JobKind, JobStatus

REPEATED = (JobKind.BACKUP, JobKind.STANDBY_SYNC)


def recovered() -> ColumnElement[bool]:
    """The same work succeeded for this account after the failure."""
    later = aliased(Job)
    return and_(
        Job.kind.in_(REPEATED),
        exists()
        .where(
            later.account_id == Job.account_id,
            later.kind == Job.kind,
            later.status == JobStatus.SUCCEEDED,
            later.finished_at > Job.finished_at,
        )
        .correlate(Job),
    )


def unresolved() -> ColumnElement[bool]:
    """Failed, and not recovered since."""
    return and_(Job.status == JobStatus.FAILED, ~recovered())


def since(limit: datetime) -> ColumnElement[Any]:
    """Finished after ``limit`` (created after it, for a job not finished yet)."""
    return func.coalesce(Job.finished_at, Job.created_at) >= limit
