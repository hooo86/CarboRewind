"""One alert per backup run, not one per mailbox.

A run is every backup queued together: one slot of a policy (scheduler), or a backup of
several mailboxes started by hand (selection, « Lancer maintenant » of a policy). Its jobs
carry the same ``params.run``. They raise no ``job_failed`` / ``backup_partial`` of their
own: once none of them is queued or running, the scheduler sends one ``backup_run``
summary if any mailbox failed or is partial. A single mailbox backed up by hand has no run
and keeps its own alerts.

Restores of several mailboxes started together (``POST /api/restores/bulk``) work the same
way: their jobs share a ``params.run`` starting with ``restore:`` and raise one
``restore_run`` summary instead of a ``job_failed`` / ``restore_failed`` per mailbox.
"""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from .db.models import (
    Account,
    Job,
    JobKind,
    JobStatus,
    Notification,
    Policy,
    Snapshot,
    SnapshotStatus,
)
from .notifications import load_config, notify

PENDING = (JobStatus.QUEUED, JobStatus.RUNNING)
# Runs whose last job finished within this window are looked at.
WINDOW = timedelta(days=2)
MAX_LINES = 40


def manual_run() -> str:
    return f"manual:{uuid.uuid4().hex}"


def restore_run() -> str:
    return f"restore:{uuid.uuid4().hex}"


def dedup(run: str) -> str:
    return f"backup_run:{run}"


async def notify_finished(db: AsyncSession, now: datetime) -> int:
    """From the scheduler: one summary per finished run that had failures."""
    run = Job.params["run"].astext
    rows = (
        await db.execute(
            select(
                run.label("run"),
                func.count().filter(Job.status.in_(PENDING)).label("pending"),
                func.count().filter(Job.status == JobStatus.FAILED).label("failed"),
                func.max(Job.finished_at).label("last"),
            )
            .where(
                Job.kind.in_((JobKind.BACKUP, JobKind.RESTORE)),
                run.is_not(None),
                Job.created_at >= now - WINDOW - timedelta(days=1),
            )
            .group_by(run)
        )
    ).all()
    candidates = [r.run for r in rows if r.pending == 0 and r.last and r.last >= now - WINDOW]
    if not candidates:
        return 0
    keys = [dedup(r) for r in candidates]
    done = {
        str(k).removesuffix(":telegram")
        for k in await db.scalars(
            select(Notification.dedup_key).where(
                Notification.dedup_key.in_(keys + [f"{k}:telegram" for k in keys])
            )
        )
    }
    sent = 0
    for key in candidates:
        if dedup(key) in done:
            continue
        if await _summarise(db, key):
            sent += 1
    return sent


async def _summarise(db: AsyncSession, key: str) -> bool:
    if key.startswith("restore:"):
        return await _summarise_restore(db, key)
    jobs = list(
        (
            await db.execute(
                select(Job, Account.email, Snapshot.status)
                .outerjoin(Account, Account.id == Job.account_id)
                .outerjoin(Snapshot, Snapshot.job_id == Job.id)
                .where(Job.kind == JobKind.BACKUP, Job.params["run"].astext == key)
                .order_by(Account.email)
            )
        ).all()
    )
    failed = [(email, job.error) for job, email, _ in jobs if job.status is JobStatus.FAILED]
    partial = [
        email
        for job, email, snap in jobs
        if job.status is JobStatus.SUCCEEDED and snap is SnapshotStatus.PARTIAL
    ]
    if not failed and not partial:
        return False
    ok = sum(1 for job, _, snap in jobs if job.status is JobStatus.SUCCEEDED) - len(partial)
    cancelled = sum(1 for job, _, _ in jobs if job.status is JobStatus.CANCELLED)
    first = jobs[0][0]
    name = await _name(db, first, len(jobs))
    lines: list[str] = []
    # Same error for many mailboxes (Carbonio down, token refused…): said once.
    by_error: dict[str, list[str]] = {}
    for email, error in failed:
        by_error.setdefault((error or "?").splitlines()[0][:300], []).append(email or "?")
    for error, emails in sorted(by_error.items(), key=lambda kv: -len(kv[1])):
        shown = ", ".join(emails[:10]) + (f" … (+{len(emails) - 10})" if len(emails) > 10 else "")
        lines.append(f"- {error}\n  {len(emails)} : {shown}")
        if len(lines) >= MAX_LINES:
            break
    partial_text = ", ".join(p or "?" for p in partial[:20])
    if len(partial) > 20:
        partial_text += f" … (+{len(partial) - 20})"
    started = min(job.created_at for job, _, _ in jobs)
    values: dict[str, Any] = {
        "name": name,
        "total": len(jobs),
        "ok": ok,
        "failed": len(failed),
        "partial": len(partial),
        "cancelled": cancelled,
        "started": started.strftime("%Y-%m-%d %H:%M UTC"),
        "list": "\n".join(lines) or "-",
        "partial_list": partial_text or "-",
    }
    return await notify(db, "backup_run", dedup_key=dedup(key), **values)


async def _summarise_restore(db: AsyncSession, key: str) -> bool:
    jobs = list(
        (
            await db.execute(
                select(Job, Account.email)
                .outerjoin(Account, Account.id == Job.account_id)
                .where(Job.kind == JobKind.RESTORE, Job.params["run"].astext == key)
                .order_by(Account.email)
            )
        ).all()
    )
    failed = [(email, job.error) for job, email in jobs if job.status is JobStatus.FAILED]
    partial = [
        (email, int((job.progress or {}).get("failed_count") or 0))
        for job, email in jobs
        if job.status is JobStatus.SUCCEEDED and (job.progress or {}).get("failed_count")
    ]
    if not jobs or (not failed and not partial) or jobs[0][0].params.get("dry_run"):
        return False
    lines: list[str] = []
    by_error: dict[str, list[str]] = {}
    for email, error in failed:
        by_error.setdefault((error or "?").splitlines()[0][:300], []).append(email or "?")
    for error, emails in sorted(by_error.items(), key=lambda kv: -len(kv[1])):
        shown = ", ".join(emails[:10]) + (f" … (+{len(emails) - 10})" if len(emails) > 10 else "")
        lines.append(f"- {error}\n  {len(emails)} : {shown}")
        if len(lines) >= MAX_LINES:
            break
    partial_text = ", ".join(f"{e or '?'} ({n})" for e, n in partial[:20])
    if len(partial) > 20:
        partial_text += f" … (+{len(partial) - 20})"
    ok = sum(1 for job, _ in jobs if job.status is JobStatus.SUCCEEDED) - len(partial)
    values: dict[str, Any] = {
        "total": len(jobs),
        "ok": ok,
        "failed": len(failed),
        "partial": len(partial),
        "cancelled": sum(1 for job, _ in jobs if job.status is JobStatus.CANCELLED),
        "started": min(job.created_at for job, _ in jobs).strftime("%Y-%m-%d %H:%M UTC"),
        "list": "\n".join(lines) or "-",
        "partial_list": partial_text or "-",
    }
    return await notify(db, "restore_run", dedup_key=dedup(key), **values)


async def _name(db: AsyncSession, job: Job, count: int) -> str:
    if job.policy_id is not None:
        policy = await db.get(Policy, job.policy_id)
        if policy is not None:
            return policy.name
    language = (await load_config(db)).language
    return f"manuelle ({count})" if language == "fr" else f"manual ({count})"
