"""Scheduler: turns policies into backup jobs, applies retention, requests purges.

Runs as ``carborewind-api scheduler`` (its own container). Every tick is one transaction
guarded by a PostgreSQL advisory lock, so two schedulers never double-book, and job
idempotency keys (``policy:<id>:<slot>:<account>``) make a replayed tick harmless.

Purge safety
------------
Retention only changes the catalogue: expired snapshots are marked ``expired`` and catalogue
rows no kept snapshot needs are deleted. Repository files are removed later by a ``purge``
job executed by the agent, whose blob list is computed **when the agent claims it**: the
agent runs one job at a time, so no backup is writing (and deduplicating against) the
repository at that moment. Blobs named in the checkpoint of an unfinished backup are never
listed, and snapshots that a pending restore will read are never expired.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import uuid
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from sqlalchemy import delete, exists, func, or_, select, text, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from . import (
    archiving,
    audit,
    backup_runs,
    blacklist,
    carbonio_upgrade,
    firewall,
    mail_traffic,
    migration_jobs,
    monitoring,
    rebuild,
    restore_test,
    server_backup,
    server_cert,
    standby,
    storage_settings,
)
from .config import Settings
from .db.models import (
    Account,
    AccountListMember,
    AccountStatus,
    ActorType,
    ArchivedMessage,
    BackupType,
    Blob,
    FolderVersion,
    ItemVersion,
    Job,
    JobKind,
    JobStatus,
    Outcome,
    Policy,
    PolicyAccount,
    Snapshot,
    SnapshotStatus,
    TargetType,
)
from .notifications import deliver_pending, periodic_alerts
from .scheduling import Cron, CronError, Retention, snapshots_to_keep, zone

log = logging.getLogger(__name__)

# Touched on every loop: the container healthcheck (docker-compose.prod.yml) reads its age.
# The image's own healthcheck polls the API port, which the scheduler does not serve.
ALIVE = Path("/tmp/carborewind-scheduler.alive")  # noqa: S108 - only its age is read


def _alive() -> None:
    with contextlib.suppress(OSError):
        ALIVE.touch()


LOCK_ID = 0x0C4B0_5C4E  # pg_advisory_xact_lock key shared by every scheduler
MAX_PURGE_BLOBS = 20_000
MAX_PURGE_MANIFESTS = 2_000
PENDING = (JobStatus.QUEUED, JobStatus.RUNNING)
KEPT = (SnapshotStatus.COMPLETE, SnapshotStatus.PARTIAL)


@dataclass
class TickReport:
    jobs_queued: int = 0
    snapshots_expired: int = 0
    versions_pruned: int = 0
    purge_job: uuid.UUID | None = None
    replicate_job: uuid.UUID | None = None
    verify_jobs: list[uuid.UUID] = field(default_factory=list)
    notifications_queued: int = 0
    notifications_sent: int = 0
    errors: list[str] = field(default_factory=list)


def _accounts_of(policy: Policy) -> Any:
    query = select(Account.id).where(
        Account.status.in_([AccountStatus.ACTIVE, AccountStatus.LOCKED])
    )
    if policy.target_type is TargetType.DOMAIN:
        query = query.where(Account.domain_id == policy.target_id)
    elif policy.target_type is TargetType.ACCOUNT:
        query = query.where(Account.id == policy.target_id)
    elif policy.target_type is TargetType.ACCOUNTS:
        query = query.where(
            Account.id.in_(
                select(PolicyAccount.account_id).where(PolicyAccount.policy_id == policy.id)
            )
        )
    elif policy.target_type is TargetType.LIST:
        query = query.where(
            Account.id.in_(
                select(AccountListMember.account_id).where(
                    AccountListMember.list_id == policy.target_id
                )
            )
        )
    return query


async def _busy_accounts(db: AsyncSession) -> set[uuid.UUID]:
    rows = await db.scalars(
        select(Job.account_id).where(
            Job.kind == JobKind.BACKUP, Job.status.in_(PENDING), Job.account_id.is_not(None)
        )
    )
    return {r for r in rows if r is not None}


async def _due_slot(
    schedule: str, since: datetime, now: datetime, tz: str, name: str, report: TickReport
) -> datetime | None:
    try:
        slot = Cron.parse(schedule).last_slot(since, now, zone(tz))
    except CronError as exc:  # validated by the API; a manual DB edit could still break it
        report.errors.append(f"policy {name}: {exc}")
        return None
    return slot.astimezone(UTC) if slot is not None else None


async def _queue_slot(
    db: AsyncSession,
    policy: Policy,
    slot_utc: datetime,
    backup_type: BackupType,
    busy: set[uuid.UUID],
    report: TickReport,
    prefix: str = "policy",
) -> None:
    """Queue one backup per covered account that is not already being backed up."""
    accounts = [a for a in await db.scalars(_accounts_of(policy)) if a not in busy]
    queued = 0
    if accounts:
        rows = [
            {
                "kind": JobKind.BACKUP,
                "status": JobStatus.QUEUED,
                "account_id": account,
                "policy_id": policy.id,
                "priority": policy.priority,
                "params": {
                    "backup_type": backup_type.value,
                    # One alert for the whole slot (backup_runs), not one per mailbox.
                    "run": f"{prefix}:{policy.id}:{slot_utc:%Y%m%dT%H%M}",
                },
                "idempotency_key": f"{prefix}:{policy.id}:{slot_utc:%Y%m%dT%H%M}:{account}",
            }
            for account in accounts
        ]
        result = await db.execute(
            insert(Job)
            .values(rows)
            # Same slot already queued, or a backup of the account already pending.
            .on_conflict_do_nothing()
            .returning(Job.id)
        )
        queued = len(result.all())
        report.jobs_queued += queued
        busy.update(accounts)
    await audit.record(
        db,
        action="policy.run",
        outcome=Outcome.SUCCESS,
        actor_type=ActorType.SYSTEM,
        actor_name="scheduler",
        target_type="policy",
        target_id=str(policy.id),
        details={
            "policy": policy.name,
            "slot": slot_utc.isoformat(),
            "type": backup_type.value,
            "jobs": queued,
        },
    )


async def enqueue_due_backups(db: AsyncSession, now: datetime, report: TickReport) -> None:
    busy = await _busy_accounts(db)
    policies = await db.scalars(
        select(Policy).where(Policy.enabled.is_(True)).order_by(Policy.priority, Policy.name)
    )
    for policy in policies:
        # The full backup first: when both schedules fall at once, it replaces the other.
        if policy.full_schedule:
            since = policy.full_last_run_at or policy.last_run_at or policy.created_at
            full_slot = await _due_slot(
                policy.full_schedule, since, now, policy.timezone, policy.name, report
            )
            if full_slot is not None:
                await _queue_slot(
                    db, policy, full_slot, BackupType.FULL, busy, report, "policy-full"
                )
                policy.full_last_run_at = full_slot
        slot = await _due_slot(
            policy.schedule,
            policy.last_run_at or policy.created_at,
            now,
            policy.timezone,
            policy.name,
            report,
        )
        if slot is not None:
            await _queue_slot(db, policy, slot, policy.backup_type, busy, report)
            policy.last_run_at = slot


async def _rules_by_account(db: AsyncSession) -> dict[uuid.UUID, tuple[Retention, str] | None]:
    """Merged retention per covered account; None when one policy keeps everything."""
    rules: dict[uuid.UUID, tuple[Retention, str] | None] = {}
    for policy in await db.scalars(select(Policy).where(Policy.enabled.is_(True))):
        rule = Retention.from_json(policy.retention)
        for account in await db.scalars(_accounts_of(policy)):
            if account in rules and rules[account] is None:
                continue
            if rule.unlimited:
                rules[account] = None
                continue
            current = rules.get(account)
            rules[account] = (
                (current[0].merge(rule), current[1]) if current else (rule, policy.timezone)
            )
    return rules


async def apply_retention(db: AsyncSession, report: TickReport) -> None:
    pending_restores = await db.scalars(
        select(Job.params["snapshot_id"].astext).where(
            Job.kind == JobKind.RESTORE, Job.status.in_(PENDING)
        )
    )
    protected = {uuid.UUID(s) for s in pending_restores if s}
    for account_id, rule in (await _rules_by_account(db)).items():
        if rule is None:
            continue
        retention, tz = rule
        snaps = (
            await db.execute(
                select(Snapshot.id, Snapshot.seq, Snapshot.taken_at, Snapshot.status).where(
                    Snapshot.account_id == account_id,
                    Snapshot.status.in_((*KEPT, SnapshotStatus.LOST)),
                )
            )
        ).all()
        usable = [(s.seq, s.taken_at) for s in snaps if s.status in KEPT]
        # A lost snapshot never takes the place of a usable one, and stays listed as long as
        # it would have been kept.
        keep = snapshots_to_keep(usable, retention, zone(tz)) | snapshots_to_keep(
            [(s.seq, s.taken_at) for s in snaps], retention, zone(tz)
        )
        expire = [s.id for s in snaps if s.seq not in keep and s.id not in protected]
        if not expire:
            continue
        await db.execute(
            update(Snapshot).where(Snapshot.id.in_(expire)).values(status=SnapshotStatus.EXPIRED)
        )
        report.snapshots_expired += len(expire)
        report.versions_pruned += await _prune_catalogue(db, account_id)
        await audit.record(
            db,
            action="retention.apply",
            outcome=Outcome.SUCCESS,
            actor_type=ActorType.SYSTEM,
            actor_name="scheduler",
            target_type="account",
            target_id=str(account_id),
            details={"expired": len(expire), "kept": len(snaps) - len(expire)},
        )


async def _prune_catalogue(db: AsyncSession, account_id: uuid.UUID) -> int:
    """Delete catalogue rows that no remaining snapshot of the account needs.

    Lost snapshots count: they are usable again if their manifest comes back.
    """
    pruned = 0
    for model in (ItemVersion, FolderVersion):
        needed = exists().where(
            Snapshot.account_id == model.account_id,
            Snapshot.status.in_((*KEPT, SnapshotStatus.LOST)),
            Snapshot.seq >= model.from_seq,
            or_(model.to_seq.is_(None), Snapshot.seq < model.to_seq),
        )
        result = await db.execute(delete(model).where(model.account_id == account_id, ~needed))
        pruned += int(result.rowcount or 0)  # type: ignore[attr-defined]
    return pruned


def orphan_blobs_query(limit: int) -> Any:
    referenced = or_(
        exists().where(ItemVersion.content_blob_id == Blob.id),
        exists().where(ItemVersion.meta_blob_id == Blob.id),
        exists().where(ArchivedMessage.content_blob_id == Blob.id),
        exists().where(ArchivedMessage.meta_blob_id == Blob.id),
    )
    return select(Blob.id).where(~referenced).order_by(Blob.id).limit(limit)


async def blobs_in_checkpoints(db: AsyncSession) -> set[str]:
    """Blobs written by unfinished backups or archive runs: a resumed job trusts them."""
    out: set[str] = set()
    checkpoints = await db.scalars(
        select(Job.checkpoint).where(
            Job.kind.in_([JobKind.BACKUP, JobKind.ARCHIVE]),
            Job.status.in_(PENDING),
            Job.checkpoint.is_not(None),
        )
    )
    for checkpoint in checkpoints:
        for entry in (checkpoint or {}).get("done", {}).values():
            out.update(v for k, v in entry.items() if k in ("blob", "meta_blob") and v)
    return out


async def purge_plan(db: AsyncSession) -> dict[str, Any]:
    """What a purge job claimed now may delete (computed at claim time, see module doc)."""
    rows = await db.execute(
        select(Snapshot.id, Account.carbonio_id)
        .join(Account, Account.id == Snapshot.account_id)
        .where(Snapshot.status == SnapshotStatus.EXPIRED, Snapshot.purged_at.is_(None))
        .limit(MAX_PURGE_MANIFESTS)
    )
    manifests = [{"account": carbonio, "snapshot": str(sid)} for sid, carbonio in rows]
    keep = await blobs_in_checkpoints(db)
    blobs = [b for b in await db.scalars(orphan_blobs_query(MAX_PURGE_BLOBS)) if b not in keep]
    return {
        "manifests": manifests,
        "blobs": blobs,
        "archives": await archiving.purgeable_archives(db),
    }


async def enqueue_purge(db: AsyncSession, report: TickReport) -> None:
    pending = await db.scalar(
        select(func.count()).where(Job.kind == JobKind.PURGE, Job.status.in_(PENDING))
    )
    if pending:
        return
    expired = await db.scalar(
        select(func.count()).where(
            Snapshot.status == SnapshotStatus.EXPIRED, Snapshot.purged_at.is_(None)
        )
    )
    orphan = await db.scalar(orphan_blobs_query(1))
    archives = (await db.execute(archiving.purgeable_archives_query(1))).first()
    if not expired and orphan is None and archives is None:
        return
    job = Job(kind=JobKind.PURGE, status=JobStatus.QUEUED, priority=200, params={})
    db.add(job)
    await db.flush()
    report.purge_job = job.id


REPLICATE_BACKOFF = timedelta(hours=1)


async def enqueue_replicate(db: AsyncSession, now: datetime, report: TickReport) -> None:
    """Refresh copy 02 when the repository changed since its last refresh."""
    cfg = await storage_settings.load(db)
    if cfg.copy is None:
        return
    pending = await db.scalar(
        select(func.count()).where(Job.kind == JobKind.REPLICATE, Job.status.in_(PENDING))
    )
    if pending:
        return
    last = await db.scalar(
        select(Job).where(Job.kind == JobKind.REPLICATE).order_by(Job.created_at.desc()).limit(1)
    )
    if (
        last is not None
        and last.status is JobStatus.FAILED
        and (last.finished_at or last.created_at) > now - REPLICATE_BACKOFF
    ):
        return  # do not hammer an unreachable NAS; the failure was notified
    done = await db.scalar(
        select(func.max(Job.started_at)).where(
            Job.kind == JobKind.REPLICATE, Job.status == JobStatus.SUCCEEDED
        )
    )
    changed = await db.scalar(
        select(func.max(Job.finished_at)).where(
            Job.kind.in_([JobKind.BACKUP, JobKind.PURGE, JobKind.SERVER_BACKUP]),
            Job.status == JobStatus.SUCCEEDED,
        )
    )
    if changed is None or (done is not None and changed <= done):
        return
    job = Job(kind=JobKind.REPLICATE, status=JobStatus.QUEUED, priority=210, max_attempts=2)
    db.add(job)
    await db.flush()
    report.replicate_job = job.id


async def tick(db: AsyncSession, now: datetime, *, retention: bool = True) -> TickReport:
    """One scheduling pass, in the caller's transaction."""
    report = TickReport()
    await db.execute(text("SELECT pg_advisory_xact_lock(:k)"), {"k": LOCK_ID})
    await enqueue_due_backups(db, now, report)
    archived, errors = await archiving.enqueue_due(db, now)
    report.jobs_queued += archived
    report.errors.extend(errors)
    report.notifications_queued = await periodic_alerts(db, now)
    report.notifications_queued += await backup_runs.notify_finished(db, now)
    report.notifications_queued += await migration_jobs.notify_finished_batches(db, now)
    await enqueue_replicate(db, now, report)
    report.jobs_queued += await standby.enqueue_due(db, now)
    report.verify_jobs = await monitoring.enqueue_verify(db, now)
    await restore_test.enqueue_due(db, now)
    report.jobs_queued += await migration_jobs.enqueue_auto_sync(db, now)
    report.jobs_queued += await server_backup.enqueue_due(db, now)
    try:
        await blacklist.due_check(db, now)
    except Exception as exc:  # DNS trouble must not stop the scheduler
        report.errors.append(f"blacklist check: {exc!r}")
    if retention:
        try:  # HTTPS certificate of this server: expiry, Let's Encrypt renewals
            async with db.begin_nested():
                await server_cert.supervise(db, now)
        except Exception as exc:
            report.errors.append(f"server certificate check: {exc!r}")
        report.notifications_queued += await monitoring.periodic_alerts(db, now)
        await monitoring.prune(db, now)
        await mail_traffic.prune(db, now)
        await firewall.prune(db, now)
        await archiving.prune_fetched(db, now)
        await archiving.apply_retention(db, now)
        await apply_retention(db, report)
        await enqueue_purge(db, report)
    return report


async def run_forever(
    factory: async_sessionmaker[AsyncSession],
    settings: Settings | None = None,
    *,
    interval: float = 60.0,
    retention_every: int = 60,
    stop: asyncio.Event | None = None,
) -> None:
    """Tick every ``interval`` seconds; retention and purge every ``retention_every`` ticks."""
    stop = stop or asyncio.Event()
    count = 0
    rebuild_task: asyncio.Task[None] | None = None
    upgrade_task: asyncio.Task[None] | None = None
    if settings is not None:
        # A rebuild cut by a restart of the scheduler cannot resume by itself: its password
        # was only in memory.
        async with factory() as db, db.begin():
            state = await rebuild.load(db)
            if state.get("status") == "running":
                state["status"], state["error"] = "interrupted", "scheduler restarted"
                await rebuild.save(db, state)
            state = await carbonio_upgrade.load(db)
            if state.get("status") == "running":
                state["status"], state["error"] = "interrupted", "scheduler restarted"
                await carbonio_upgrade.save(db, state)
    while not stop.is_set():
        _alive()
        if settings is not None and (rebuild_task is None or rebuild_task.done()):
            try:
                async with factory() as db:
                    queued = (await rebuild.load(db)).get("status") == "queued"
                if queued:
                    rebuild_task = asyncio.create_task(rebuild.run(factory, settings))
            except Exception:
                log.exception("rebuild: cannot start")
        if settings is not None and (upgrade_task is None or upgrade_task.done()):
            try:
                async with factory() as db:
                    queued = (await carbonio_upgrade.load(db)).get("status") == "queued"
                if queued:
                    upgrade_task = asyncio.create_task(carbonio_upgrade.run(factory, settings))
            except Exception:
                log.exception("carbonio upgrade: cannot start")
        try:
            async with factory() as db, db.begin():
                report = await tick(db, datetime.now(UTC), retention=count % retention_every == 0)
            if settings is not None:
                # Separate transaction: a slow mail server must not hold the scheduler lock.
                async with factory() as db, db.begin():
                    report.notifications_sent = await deliver_pending(
                        db, settings, datetime.now(UTC)
                    )
            if (
                report.jobs_queued
                or report.snapshots_expired
                or report.purge_job
                or report.notifications_sent
            ):
                log.info(
                    "scheduler: %s job(s) queued, %s snapshot(s) expired, purge %s, "
                    "%s notification(s) sent",
                    report.jobs_queued,
                    report.snapshots_expired,
                    report.purge_job or "-",
                    report.notifications_sent,
                )
            for error in report.errors:
                log.error("scheduler: %s", error)
        except Exception:  # keep scheduling even if one tick fails (DB restart…)
            log.exception("scheduler tick failed")
        count += 1
        with contextlib.suppress(TimeoutError):
            await asyncio.wait_for(stop.wait(), timeout=interval)
