"""Agent side of migrations: what a ``migrate`` job carries, and what its result changes.

The IMAP credentials are decrypted only here, when an agent claims the job, and travel in
the claim answer (mutual TLS); they are never stored in the job row.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from .config import Settings
from .db.models import (
    Account,
    AccountStatus,
    Job,
    JobKind,
    JobStatus,
    MigrationAuth,
    MigrationBatch,
    MigrationMailbox,
    MigrationSource,
)
from .notifications import SecretKeyError, decrypt, notify

ACTIVE = (JobStatus.QUEUED, JobStatus.RUNNING)


class MigrationSpecError(Exception):
    """The job cannot run (mailbox removed, password missing or undecryptable)."""


async def job_spec(db: AsyncSession, settings: Settings, job: Job) -> dict[str, Any]:
    """``migration`` field of the claim answer."""
    mailbox = await db.get(MigrationMailbox, uuid.UUID(str(job.params.get("mailbox_id"))))
    if mailbox is None:
        raise MigrationSpecError("mailbox removed from its migration batch")
    batch = await db.get(MigrationBatch, mailbox.batch_id)
    source = await db.get(MigrationSource, batch.source_id) if batch else None
    if batch is None or source is None:  # pragma: no cover - FKs
        raise MigrationSpecError("migration batch removed")
    login = mailbox.source_login or mailbox.source_email
    try:
        if source.auth_mode is MigrationAuth.PASSWORD:
            if not mailbox.password_enc:
                raise MigrationSpecError(f"no password for {login}")
            auth = {
                "auth": "login",
                "username": login,
                "password": decrypt(settings, mailbox.password_enc),
            }
        else:
            if not source.master_password_enc or not source.master_username:
                raise MigrationSpecError("the source has no master user password")
            password = decrypt(settings, source.master_password_enc)
            if source.auth_mode is MigrationAuth.MASTER_PLAIN:
                auth = {
                    "auth": "plain",
                    "username": source.master_username,
                    "password": password,
                    "authzid": login,
                }
            else:
                auth = {
                    "auth": "login",
                    "username": f"{login}{source.master_separator}{source.master_username}",
                    "password": password,
                }
    except SecretKeyError as exc:
        raise MigrationSpecError(str(exc)) from exc
    options = dict(batch.options or {})
    if mailbox.root:
        options["root"] = mailbox.root
    return {
        "imap": {
            "host": source.host,
            "port": source.port,
            "security": source.security.value,
            "verify_tls": source.verify_tls,
            **auth,
        },
        "options": options,
        "state": mailbox.state or {},
        "dry_run": bool(job.params.get("dry_run")),
    }


def record_result(mailbox: MigrationMailbox, result: dict[str, Any], now: datetime) -> None:
    """Keep the new incremental state and the figures shown in the interface."""
    folders = result.get("folders") or []
    if result.get("dry_run"):
        mailbox.stats = {
            **(mailbox.stats or {}),
            "plan": {
                "messages": sum(int(f.get("new", 0)) for f in folders),
                "total": sum(int(f.get("total", 0)) for f in folders),
                "folders": len(folders),
                "at": now.isoformat(),
            },
        }
        return
    previous = mailbox.stats or {}
    mailbox.state = result.get("state") or {}
    mailbox.stats = {
        **{k: v for k, v in previous.items() if k == "plan"},
        "copied": int(result.get("copied", 0)),
        "duplicates": int(result.get("duplicates", 0)),
        "failed": int(result.get("failed_count", 0)),
        "bytes": int(result.get("bytes", 0)),
        "folders": len(folders),
        "cancelled": bool(result.get("cancelled")),
        "total_copied": int(previous.get("total_copied", 0)) + int(result.get("copied", 0)),
        "total_bytes": int(previous.get("total_bytes", 0)) + int(result.get("bytes", 0)),
        "finished_at": now.isoformat(),
    }
    mailbox.last_run_at = now


async def notify_batch_done(db: AsyncSession, job: Job) -> bool:
    """Queue ``migration_done`` when the last copy of a batch is over."""
    batch_id = job.params.get("batch_id")
    if job.kind is not JobKind.MIGRATE or not batch_id or job.params.get("dry_run"):
        return False
    remaining = await db.scalar(
        select(func.count())
        .select_from(Job)
        .where(
            Job.kind == JobKind.MIGRATE,
            Job.status.in_([JobStatus.QUEUED, JobStatus.RUNNING]),
            Job.params["batch_id"].astext == str(batch_id),
            Job.id != job.id,
        )
    )
    batch = await db.get(MigrationBatch, uuid.UUID(str(batch_id)))
    if remaining or batch is None:
        return False
    rows = (
        await db.execute(
            select(MigrationMailbox, Job)
            .join(Job, Job.id == MigrationMailbox.last_job_id)
            .where(MigrationMailbox.batch_id == batch.id)
        )
    ).all()
    done = failed = copied = errors = 0
    for mailbox, last in rows:
        if last.params.get("dry_run"):
            continue
        stats = mailbox.stats or {}
        if last.status is JobStatus.SUCCEEDED:
            done += 1
        elif last.status is JobStatus.FAILED:
            failed += 1
        copied += int(stats.get("total_copied", 0))
        errors += int(stats.get("failed", 0))
    if job.params.get("auto") and not failed:
        return False  # automatic synchronisation: only failures are worth a message
    return await notify(
        db,
        "migration_done",
        dedup_key=f"migration_done:{batch.id}:{job.id}",
        batch=batch.name,
        done=done,
        failed=failed,
        copied=copied,
        errors=errors,
    )


async def mailbox_rows(
    db: AsyncSession, batch_ids: list[uuid.UUID]
) -> list[tuple[MigrationMailbox, Account | None, Job | None]]:
    rows = await db.execute(
        select(MigrationMailbox, Account, Job)
        .outerjoin(Account, Account.id == MigrationMailbox.target_account_id)
        .outerjoin(Job, Job.id == MigrationMailbox.last_job_id)
        .where(MigrationMailbox.batch_id.in_(batch_ids))
        .order_by(MigrationMailbox.source_email, Account.email)
    )
    return [(m, a, j) for m, a, j in rows]


async def queue_copies(
    db: AsyncSession,
    batch: MigrationBatch,
    source: MigrationSource,
    *,
    wanted: set[uuid.UUID] | None = None,
    dry_run: bool = False,
    created_by: uuid.UUID | None = None,
    auto: bool = False,
) -> tuple[int, list[dict[str, str]]]:
    """Queue one copy (or connection test) per mailbox ready for it: (queued, skipped)."""
    queued = 0
    skipped: list[dict[str, str]] = []
    for mailbox, account, job in await mailbox_rows(db, [batch.id]):
        if wanted is not None and mailbox.id not in wanted:
            continue
        reason = None
        if account is None:
            reason = "no destination"
        elif account.status is AccountStatus.DELETED:
            reason = "destination deleted"
        elif source.auth_mode is MigrationAuth.PASSWORD and not mailbox.password_enc:
            reason = "no password"
        elif job is not None and job.status in ACTIVE:
            reason = "already queued or running"
        if reason or account is None:
            skipped.append(
                {"id": str(mailbox.id), "source": mailbox.source_email, "reason": reason or ""}
            )
            continue
        new_job = Job(
            kind=JobKind.MIGRATE,
            status=JobStatus.QUEUED,
            account_id=account.id,
            created_by=created_by,
            priority=60 if dry_run else 120,  # tests before copies, after backups
            max_attempts=1 if dry_run else 5,
            params={
                "batch_id": str(batch.id),
                "mailbox_id": str(mailbox.id),
                "source_email": mailbox.source_email,
                "dry_run": dry_run,
                **({"auto": True} if auto else {}),
            },
        )
        db.add(new_job)
        await db.flush()
        mailbox.last_job_id = new_job.id
        queued += 1
    return queued, skipped


async def enqueue_auto_sync(db: AsyncSession, now: datetime) -> int:
    """Start the incremental synchronisation of every batch whose interval is over.

    A batch with copies still queued or running waits for them: its next run starts the
    interval after the previous one started, or at the next tick once they are over.
    """
    total = 0
    batches = await db.scalars(
        select(MigrationBatch).where(MigrationBatch.auto_sync_minutes.is_not(None))
    )
    for batch in batches:
        minutes = int(batch.auto_sync_minutes or 0)
        if batch.auto_sync_at is not None and batch.auto_sync_at + timedelta(minutes=minutes) > now:
            continue
        busy = await db.scalar(
            select(func.count())
            .select_from(Job)
            .where(
                Job.kind == JobKind.MIGRATE,
                Job.status.in_(ACTIVE),
                Job.params["batch_id"].astext == str(batch.id),
            )
        )
        if busy:
            continue
        source = await db.get(MigrationSource, batch.source_id)
        if source is None:  # pragma: no cover - FK RESTRICT
            continue
        queued, _ = await queue_copies(db, batch, source, auto=True)
        batch.auto_sync_at = now
        total += queued
    return total


def utcnow() -> datetime:
    return datetime.now(UTC)
