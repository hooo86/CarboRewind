"""``/api/dashboard/analytics`` and ``/api/notifications/feed``: the dashboard's
Analytique tab and notification centre.

Analytics are restricted to the caller's domains (``backups:read``). The feed lists the
notifications CarboRewind queued (e-mail or Telegram); it is global, administrators only.
"""

from __future__ import annotations

import uuid
from collections import defaultdict
from datetime import UTC, date, datetime, timedelta
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel
from sqlalchemy import Select, func, select

from ..authz import Permission
from ..db.models import (
    Account,
    AccountStatus,
    Job,
    JobKind,
    JobStatus,
    Notification,
    OrgUnit,
    Snapshot,
    SnapshotStatus,
)
from .deps import DbSession, Principal, require

router = APIRouter(tags=["dashboard"])

Reader = Annotated[Principal, Depends(require(Permission.BACKUPS_READ))]
Admin = Annotated[Principal, Depends(require(Permission.SETTINGS_MANAGE))]

DIRECTION_KINDS = ("dg", "dr")
PERIODS = (7, 30, 90)


class Period(BaseModel):
    succeeded: int
    failed: int
    partial: int
    success_rate: float | None  # percent, None without any finished backup


class VolumePoint(BaseModel):
    day: date
    stored_bytes: int


class EntityRow(BaseModel):
    id: uuid.UUID | None  # None: accounts without a structure
    name: str | None
    accounts: int
    used_bytes: int
    stored_bytes: int
    success_rate: float | None
    last_backup_at: datetime | None


class Analytics(BaseModel):
    days: int
    org_unit_id: uuid.UUID | None
    current: Period
    previous: Period
    avg_duration_s: float | None
    throughput_bps: float | None  # bytes read per second of backup
    growth_bytes: int  # added to the repository during the period
    stored_bytes: int  # whole repository (of the accounts in scope) now
    volume: list[VolumePoint]
    entities: list[EntityRow]
    directions: list[EntityRow]  # choices of the filter: every direction, whatever the filter


def _rate(ok: int, failed: int) -> float | None:
    done = ok + failed
    return round(100 * ok / done, 2) if done else None


def _directions(units: list[OrgUnit]) -> dict[uuid.UUID, OrgUnit]:
    """Each structure mapped to its direction: the nearest DG/DR above it (itself
    included), or its top-most ancestor when none."""
    by_id = {u.id: u for u in units}
    out: dict[uuid.UUID, OrgUnit] = {}
    for unit in units:
        node, seen = unit, set()
        found: OrgUnit | None = None
        while True:
            if node.kind in DIRECTION_KINDS:
                found = node
                break
            seen.add(node.id)
            parent = by_id.get(node.parent_id) if node.parent_id else None
            if parent is None or parent.id in seen:
                break
            node = parent
        out[unit.id] = found or node
    return out


@router.get("/api/dashboard/analytics", response_model=Analytics)
async def analytics(
    principal: Reader,
    db: DbSession,
    days: Annotated[int, Query(ge=1, le=366)] = 30,
    org_unit_id: Annotated[uuid.UUID | None, Query()] = None,
) -> Analytics:
    """Backup trends of the last ``days`` days, and the breakdown by direction."""
    if days not in PERIODS:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "days must be 7, 30 or 90")
    scope = principal.access.domains(Permission.BACKUPS_READ)
    now = datetime.now(UTC)
    since = now - timedelta(days=days)
    before = since - timedelta(days=days)

    units = list(await db.scalars(select(OrgUnit)))
    direction_of = _directions(units)

    # Accounts in scope: id -> direction id (None without a structure).
    accounts_q = select(Account.id, Account.org_unit_id, Account.used_bytes).where(
        Account.status != AccountStatus.DELETED
    )
    if scope is not None:
        accounts_q = accounts_q.where(Account.domain_id.in_(scope))
    rows = (await db.execute(accounts_q)).all()
    direction: dict[uuid.UUID, uuid.UUID | None] = {}
    used: dict[uuid.UUID, int] = {}
    for account_id, unit_id, used_bytes in rows:
        d = direction_of.get(unit_id) if unit_id else None
        direction[account_id] = d.id if d else None
        used[account_id] = int(used_bytes or 0)
    all_ids = list(direction)
    if org_unit_id is not None:
        ids = [a for a in all_ids if direction[a] == org_unit_id]
    else:
        ids = all_ids
    wanted = set(ids)

    def mine(query: Select, column: object) -> Select:  # type: ignore[type-arg]
        return query.where(column.in_(all_ids))  # type: ignore[attr-defined]

    # Backups finished in both periods, per account and status.
    finished = await db.execute(
        mine(
            select(
                Job.account_id,
                Job.status,
                Job.finished_at,
                Job.started_at,
            ).where(
                Job.kind == JobKind.BACKUP,
                Job.status.in_((JobStatus.SUCCEEDED, JobStatus.FAILED)),
                Job.finished_at >= before,
            ),
            Job.account_id,
        )
    )
    cur_ok: dict[uuid.UUID | None, int] = defaultdict(int)
    cur_ko: dict[uuid.UUID | None, int] = defaultdict(int)
    prev_ok = prev_ko = 0
    durations: list[float] = []
    for account_id, job_status, finished_at, started_at in finished.all():
        if account_id not in direction:
            continue
        ok = job_status == JobStatus.SUCCEEDED
        if finished_at >= since:
            key = direction[account_id]
            if ok:
                cur_ok[key] += 1
            else:
                cur_ko[key] += 1
            if account_id in wanted and ok and started_at is not None:
                durations.append((finished_at - started_at).total_seconds())
        elif account_id in wanted:
            prev_ok += ok
            prev_ko += not ok

    def total(counter: dict[uuid.UUID | None, int]) -> int:
        if org_unit_id is None:
            return sum(counter.values())
        return counter.get(org_unit_id, 0)

    async def partial_between(start: datetime, end: datetime) -> int:
        return int(
            await db.scalar(
                select(func.count())
                .select_from(Snapshot)
                .where(
                    Snapshot.account_id.in_(ids),
                    Snapshot.status == SnapshotStatus.PARTIAL,
                    Snapshot.taken_at >= start,
                    Snapshot.taken_at < end,
                )
            )
            or 0
        )

    current = Period(
        succeeded=total(cur_ok),
        failed=total(cur_ko),
        partial=await partial_between(since, now + timedelta(minutes=1)),
        success_rate=_rate(total(cur_ok), total(cur_ko)),
    )
    previous = Period(
        succeeded=prev_ok,
        failed=prev_ko,
        partial=await partial_between(before, since),
        success_rate=_rate(prev_ok, prev_ko),
    )

    # Snapshots of the period: bytes read (throughput) and added (growth, volume curve).
    snaps = (
        await db.execute(
            select(
                Snapshot.account_id,
                Snapshot.taken_at,
                Snapshot.size_bytes,
                Snapshot.new_bytes,
                Snapshot.status,
            ).where(Snapshot.account_id.in_(ids), Snapshot.taken_at >= since)
        )
    ).all()
    read_bytes = sum(int(s.size_bytes or 0) for s in snaps)
    growth = sum(int(s.new_bytes or 0) for s in snaps)
    per_day: dict[date, int] = defaultdict(int)
    for s in snaps:
        if s.status == SnapshotStatus.LOST:  # not in the repository's size below either
            continue
        per_day[s.taken_at.astimezone(UTC).date()] += int(s.new_bytes or 0)

    stored_rows = (
        await db.execute(
            mine(
                select(
                    Snapshot.account_id,
                    func.coalesce(func.sum(Snapshot.new_bytes), 0),
                    func.max(Snapshot.taken_at),
                )
                .where(Snapshot.status != SnapshotStatus.LOST)
                .group_by(Snapshot.account_id),
                Snapshot.account_id,
            )
        )
    ).all()
    stored: dict[uuid.UUID, int] = {a: int(b) for a, b, _ in stored_rows}
    last: dict[uuid.UUID, datetime] = {a: t for a, _, t in stored_rows if t is not None}
    stored_now = sum(stored.get(a, 0) for a in ids)

    # Repository size at the end of each day, walking back from today.
    volume: list[VolumePoint] = []
    level = stored_now
    today = now.date()
    for offset in range(days + 1):
        day = today - timedelta(days=offset)
        volume.append(VolumePoint(day=day, stored_bytes=max(level, 0)))
        level -= per_day.get(day, 0)
    volume.reverse()

    duration = sum(durations)
    names = {u.id: u.name for u in units}

    def rows_for(keys: set[uuid.UUID | None]) -> list[EntityRow]:
        out: list[EntityRow] = []
        for key in keys:
            members = [a for a in all_ids if direction[a] == key]
            if not members:
                continue
            lasts = [last[a] for a in members if a in last]
            out.append(
                EntityRow(
                    id=key,
                    name=names.get(key) if key else None,
                    accounts=len(members),
                    used_bytes=sum(used[a] for a in members),
                    stored_bytes=sum(stored.get(a, 0) for a in members),
                    success_rate=_rate(cur_ok.get(key, 0), cur_ko.get(key, 0)),
                    last_backup_at=max(lasts) if lasts else None,
                )
            )
        # Named directions first, alphabetically; accounts without a structure last.
        out.sort(key=lambda r: (r.id is None, (r.name or "").lower()))
        return out

    every = rows_for(set(direction.values()))
    return Analytics(
        days=days,
        org_unit_id=org_unit_id,
        current=current,
        previous=previous,
        avg_duration_s=round(duration / len(durations), 1) if durations else None,
        throughput_bps=round(read_bytes / duration, 1) if duration > 0 else None,
        growth_bytes=growth,
        stored_bytes=stored_now,
        volume=volume,
        entities=[r for r in every if org_unit_id is None or r.id == org_unit_id],
        directions=[r for r in every if r.id is not None],
    )


# ------------------------------------------------------------------ notification centre

Category = Literal["alert", "job", "system"]

JOB_EVENTS = {
    "job_failed",
    "backup_partial",
    "backup_run",
    "restore_failed",
    "restore_run",
    "migration_done",
    "archive_report",
    "restore_test_failed",
    "daily_digest",
    "integrity_failed",
    "integrity_lost",
}
OK_EVENTS = {
    "service_up",
    "blacklist_cleared",
    "mail_test_ok",
    "certificate_renewed",
    "server_certificate_renewed",
    "carbonio_upgrade_done",
    "migration_done",
    "backup_run",
    "restore_run",
    "carbonio_autostart",
    "archive_report",
    "daily_digest",
}


class FeedItem(BaseModel):
    id: int
    event: str
    category: Category
    severity: Literal["critical", "warning", "ok"]
    subject: str
    body: str
    channels: list[str]
    delivered: bool
    created_at: datetime


class Feed(BaseModel):
    items: list[FeedItem]


def category_of(event: str) -> Category:
    if event in JOB_EVENTS:
        return "job"
    if event in OK_EVENTS or event.startswith(("carbonio_", "agent_")):
        return "system"
    return "alert"


def severity_of(event: str) -> Literal["critical", "warning", "ok"]:
    if event in OK_EVENTS:
        return "ok"
    if event.endswith(("_failed", "_expired", "_down", "_offline", "_full")) or event in {
        "blacklisted",
        "server_disk",
        "ip_blocked",
    }:
        return "critical"
    return "warning"


@router.get("/api/notifications/feed", response_model=Feed)
async def feed(
    _: Admin,
    db: DbSession,
    limit: Annotated[int, Query(ge=1, le=100)] = 40,
) -> Feed:
    """The latest notifications, one entry per message whatever the channels."""
    rows = await db.scalars(
        select(Notification).order_by(Notification.created_at.desc()).limit(limit * 3)
    )
    items: list[FeedItem] = []
    index: dict[tuple[str, str, str], FeedItem] = {}
    for n in rows:
        # The same message queued for e-mail and Telegram in the same minute: one entry.
        key = (n.event, n.subject, n.created_at.strftime("%Y%m%d%H%M"))
        sent = n.sent_at is not None
        if key in index:
            item = index[key]
            if n.channel not in item.channels:
                item.channels.append(n.channel)
            item.delivered = item.delivered or sent
            continue
        if len(items) >= limit:
            continue
        item = FeedItem(
            id=n.id,
            event=n.event,
            category=category_of(n.event),
            severity=severity_of(n.event),
            subject=n.subject,
            body=n.body,
            channels=[n.channel],
            delivered=sent,
            created_at=n.created_at,
        )
        index[key] = item
        items.append(item)
    return Feed(items=items)
