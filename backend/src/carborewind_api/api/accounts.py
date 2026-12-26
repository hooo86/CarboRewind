"""``/api/accounts`` and ``/api/dashboard``: backup status for the web interface.

Everything is filtered by the caller's domain scope (``backups:read``).
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Query, Request
from pydantic import BaseModel, Field
from sqlalchemy import Select, and_, func, select

from .. import (
    agent_update,
    blacklist,
    job_failures,
    maintenance,
    monitoring,
    standby,
    version_info,
)
from ..authz import Permission
from ..db.models import (
    UNUSABLE,
    Account,
    AccountStatus,
    Agent,
    AgentStatus,
    BackupType,
    Domain,
    Job,
    JobStatus,
    Snapshot,
    SnapshotStatus,
)
from ..security import policy as security_policy
from .archives import summary_for
from .deps import DbSession, Principal, deny, require
from .schemas import MAX_PAGE, Page

router = APIRouter(tags=["accounts"])

Reader = Annotated[Principal, Depends(require(Permission.BACKUPS_READ))]


class SnapshotOut(BaseModel):
    id: uuid.UUID
    seq: int
    backup_type: BackupType
    status: SnapshotStatus
    taken_at: datetime
    item_count: int
    size_bytes: int
    new_bytes: int


class AccountDetail(BaseModel):
    id: uuid.UUID
    email: str
    status: AccountStatus
    domain_id: uuid.UUID
    domain: str
    last_seen_at: datetime | None
    snapshot_count: int
    last_snapshot: SnapshotOut | None
    quota_bytes: int | None = None  # None or 0: unlimited
    used_bytes: int | None = None
    password_changed_at: datetime | None = None
    password_expires_at: datetime | None = None  # None: never expires (or unknown)
    password_must_change: bool = False


class Dashboard(BaseModel):
    accounts: int
    protected_24h: int  # accounts with a complete snapshot in the last 24 hours
    never_backed_up: int
    partial_last: int  # accounts whose latest snapshot is partial
    jobs_queued: int
    jobs_running: int
    # Failed in the last 24 hours and still to deal with; the backups and standby replays that
    # succeeded since are counted apart.
    jobs_failed_24h: int
    jobs_recovered_24h: int = 0
    stored_bytes: int  # sum of new bytes written (after deduplication)
    agents_active: int | None  # global readers only
    last_agent_heartbeat: datetime | None
    # Repository location and free space per active agent (global readers only).
    storage: list[dict[str, Any]] = Field(default_factory=list)
    # Carbonio servers whose disk is nearly full or whose logs are too big (global readers).
    server_disk_alerts: list[dict[str, Any]] = Field(default_factory=list)
    # Total size of the live mailboxes (from Carbonio) and their quotas (0/None = unlimited).
    mail_used_bytes: int = 0
    mail_quota_bytes: int = 0
    # Mailboxes over the alert threshold (Monitoring settings).
    mailboxes_nearly_full: int = 0
    mailbox_alert_percent: int = 0
    # Passwords expired or expiring within password_alert_days, and the list filter for them.
    passwords_expiring: int = 0
    password_alert_days: int = 0
    password_filter: list[str] = Field(default_factory=list)
    # Archive: messages kept in the repository, and what left the mailboxes.
    archived_messages: int = 0
    archived_bytes: int = 0
    archived_removed_bytes: int = 0
    # Carbonio services down and size of the mail queue (global readers only).
    services_down: list[str] = Field(default_factory=list)
    # Storage maintenance in progress: when it ends (jobs on the repository wait).
    maintenance_until: datetime | None = None
    mail_queue_total: int | None = None
    # Public addresses found in a blacklist (global readers only): "ip (zone)".
    blacklisted: list[str] = Field(default_factory=list)
    # Carbonio CE update available, as seen by the agents (global readers only).
    carbonio_update: dict[str, Any] | None = None
    # Each Carbonio server (main, standby): version installed, update available, what is new.
    carbonio_servers: list[dict[str, Any]] = Field(default_factory=list)
    # The main and the standby server run different versions of Carbonio.
    carbonio_versions_differ: bool = False
    # Messages blocked in the mail queue for more than 24 hours (global readers only).
    stuck_mail: dict[str, Any] | None = None
    # Version of this CarboRewind server (release, commit, dates).
    server_version: dict[str, Any] = Field(default_factory=dict)
    # Each agent's version, against the package the server offers (global readers only).
    agent_package: str | None = None
    agent_versions: list[dict[str, Any]] = Field(default_factory=list)
    # Standby server: delay, failures and an overall level (global readers only; None without one).
    standby: dict[str, Any] | None = None
    # Active administrators without two-factor authentication (settings managers only).
    admins_without_2fa: int | None = None


def snapshot_out(s: Snapshot) -> SnapshotOut:
    return SnapshotOut(
        id=s.id,
        seq=s.seq,
        backup_type=s.backup_type,
        status=s.status,
        taken_at=s.taken_at,
        item_count=s.item_count,
        size_bytes=s.size_bytes,
        new_bytes=s.new_bytes,
    )


def latest_snapshots() -> Select[uuid.UUID, int]:
    """(account_id, seq) of each account's latest usable snapshot."""
    return (
        select(Snapshot.account_id, func.max(Snapshot.seq).label("seq"))
        .where(Snapshot.status.not_in(UNUSABLE))
        .group_by(Snapshot.account_id)
    )


async def _readable_account(
    db: DbSession, principal: Principal, request: Request, account_id: uuid.UUID
) -> Account:
    account = await db.get(Account, account_id)
    if account is None or not principal.access.allows(Permission.BACKUPS_READ, account.domain_id):
        # Same answer for "unknown" and "forbidden": no existence oracle.
        raise await deny(db, principal, request, Permission.BACKUPS_READ, account=str(account_id))
    return account


@router.get("/api/accounts/{account_id}", response_model=AccountDetail)
async def get_account(
    account_id: uuid.UUID, principal: Reader, db: DbSession, request: Request
) -> AccountDetail:
    account = await _readable_account(db, principal, request, account_id)
    domain = await db.get(Domain, account.domain_id)
    count = await db.scalar(
        select(func.count()).select_from(Snapshot).where(Snapshot.account_id == account.id)
    )
    last = await db.scalar(
        select(Snapshot)
        .where(Snapshot.account_id == account.id, Snapshot.status.not_in(UNUSABLE))
        .order_by(Snapshot.seq.desc())
        .limit(1)
    )
    return AccountDetail(
        id=account.id,
        email=account.email,
        status=account.status,
        domain_id=account.domain_id,
        domain=domain.name if domain else "",
        quota_bytes=account.quota_bytes,
        used_bytes=account.used_bytes,
        password_changed_at=account.password_changed_at,
        password_expires_at=account.password_expires_at,
        password_must_change=account.password_must_change,
        last_seen_at=account.last_seen_at,
        snapshot_count=count or 0,
        last_snapshot=snapshot_out(last) if last else None,
    )


@router.get("/api/accounts/{account_id}/snapshots", response_model=Page[SnapshotOut])
async def list_snapshots(
    account_id: uuid.UUID,
    principal: Reader,
    db: DbSession,
    request: Request,
    limit: Annotated[int, Query(ge=1, le=MAX_PAGE)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> Page[SnapshotOut]:
    """Snapshots of one account, most recent first."""
    account = await _readable_account(db, principal, request, account_id)
    total = await db.scalar(
        select(func.count()).select_from(Snapshot).where(Snapshot.account_id == account.id)
    )
    rows = await db.scalars(
        select(Snapshot)
        .where(Snapshot.account_id == account.id)
        .order_by(Snapshot.seq.desc())
        .limit(limit)
        .offset(offset)
    )
    return Page(items=[snapshot_out(s) for s in rows], total=total or 0, limit=limit, offset=offset)


@router.get("/api/dashboard", response_model=Dashboard)
async def dashboard(principal: Reader, db: DbSession) -> Dashboard:
    """Figures for the home page, restricted to the caller's domains."""
    scope = principal.access.domains(Permission.BACKUPS_READ)
    now = datetime.now(UTC)
    since = now - timedelta(hours=24)

    def scoped(query: Select, column: object) -> Select:  # type: ignore[type-arg]
        return query if scope is None else query.where(column.in_(scope))  # type: ignore[attr-defined]

    live = Account.status != AccountStatus.DELETED
    accounts = await db.scalar(
        scoped(select(func.count()).select_from(Account).where(live), Account.domain_id)
    )
    protected = await db.scalar(
        scoped(
            select(func.count(func.distinct(Snapshot.account_id)))
            .join(Account, Account.id == Snapshot.account_id)
            .where(live, Snapshot.taken_at >= since, Snapshot.status == SnapshotStatus.COMPLETE),
            Account.domain_id,
        )
    )
    with_snapshot = (
        select(Snapshot.account_id).where(Snapshot.status != SnapshotStatus.LOST).distinct()
    )
    never = await db.scalar(
        scoped(
            select(func.count()).select_from(Account).where(live, Account.id.not_in(with_snapshot)),
            Account.domain_id,
        )
    )
    latest = latest_snapshots().subquery()
    partial = await db.scalar(
        scoped(
            select(func.count())
            .select_from(Snapshot)
            .join(
                latest,
                and_(latest.c.account_id == Snapshot.account_id, latest.c.seq == Snapshot.seq),
            )
            .join(Account, Account.id == Snapshot.account_id)
            .where(live, Snapshot.status == SnapshotStatus.PARTIAL),
            Account.domain_id,
        )
    )

    def jobs(*conditions: object) -> Select:  # type: ignore[type-arg]
        return scoped(
            select(func.count())
            .select_from(Job)
            .join(Account, Account.id == Job.account_id)
            .where(*conditions),  # type: ignore[arg-type]
            Account.domain_id,
        )

    queued = await db.scalar(jobs(Job.status == JobStatus.QUEUED))
    running = await db.scalar(jobs(Job.status == JobStatus.RUNNING))
    failed = await db.scalar(jobs(job_failures.unresolved(), Job.finished_at >= since))
    recovered = await db.scalar(
        jobs(Job.status == JobStatus.FAILED, job_failures.recovered(), Job.finished_at >= since)
    )
    stored = await db.scalar(
        scoped(
            select(func.coalesce(func.sum(Snapshot.new_bytes), 0))
            .join(Account, Account.id == Snapshot.account_id)
            .where(Snapshot.status != SnapshotStatus.LOST),
            Account.domain_id,
        )
    )
    agents_active = last_heartbeat = None
    agent_package: str | None = None
    agent_versions: list[dict[str, Any]] = []
    storage: list[dict[str, Any]] = []
    services_down: list[str] = []
    queue_total: int | None = None
    listed: list[str] = []
    carbonio_update: dict[str, Any] | None = None
    carbonio_servers: list[dict[str, Any]] = []
    stuck_mail: dict[str, Any] | None = None
    if scope is None:
        listed = [
            f"{r['ip']} ({r['zone']})" for r in blacklist.listed(await blacklist.load_status(db))
        ]
        now = datetime.now(UTC)
        for a in await db.scalars(select(Agent).where(Agent.status == AgentStatus.ACTIVE)):
            view = monitoring.services_view(a, now)
            if view is None or view["stale"]:
                continue
            services_down += view["down"]
            update = view.get("carbonio_update")
            if isinstance(update, dict) and (update.get("available") or 0) > 0:
                carbonio_update = {**update, "agent": view["agent"]}
            if isinstance(update, dict):
                carbonio_servers.append(
                    {
                        "agent": a.name,
                        "role": a.role,
                        "core_version": update.get("core_version"),
                        "available": int(update.get("available") or 0),
                        "packages": update.get("packages") or [],
                        "changes": update.get("changes") or [],
                        "lists_at": update.get("lists_at"),
                        "checked_at": update.get("checked_at"),
                        "error": update.get("error"),
                    }
                )
            stuck = monitoring.stuck_mail(a, now)
            if stuck is not None:
                if stuck_mail is None:
                    stuck_mail = {**stuck, "agents": [a.name]}
                else:
                    stuck_mail = {
                        "count": stuck_mail["count"] + stuck["count"],
                        "oldest": min(stuck_mail["oldest"], stuck["oldest"]),
                        "queues": sorted({*stuck_mail["queues"], *stuck["queues"]}),
                        "partial": stuck_mail["partial"] or stuck["partial"],
                        "agents": [*stuck_mail["agents"], a.name],
                    }
            if view["queue_total"] is not None:
                queue_total = (queue_total or 0) + int(view["queue_total"])
        agents_active = await db.scalar(
            select(func.count()).select_from(Agent).where(Agent.status == AgentStatus.ACTIVE)
        )
        last_heartbeat = await db.scalar(select(func.max(Agent.last_heartbeat_at)))
        package = agent_update.published()
        agent_package = package["version"] if package else None
        for a in await db.scalars(
            select(Agent)
            .where(Agent.status == AgentStatus.ACTIVE)
            .order_by(Agent.role != "primary", Agent.name)
        ):
            upgrade = (a.storage or {}).get("upgrade") or {}
            agent_versions.append(
                {
                    "agent": a.name,
                    "role": a.role,
                    "version": a.version,
                    **version_info.split_package_version(a.version),
                    "up_to_date": None if agent_package is None else a.version == agent_package,
                    "last_seen": a.last_heartbeat_at.isoformat() if a.last_heartbeat_at else None,
                    "update_error": None
                    if upgrade.get("ok") or upgrade.get("version") != agent_package
                    else upgrade.get("error"),
                }
            )
        # Agents silent for an hour (abandoned enrolments, a stopped clone) would show
        # stale disks; the primary first, then the standby servers.
        stale = datetime.now(UTC) - timedelta(hours=1)
        storage = [
            {"agent": name, "role": role, **(report or {})}
            for name, role, report in await db.execute(
                select(Agent.name, Agent.role, Agent.storage)
                .where(
                    Agent.status == AgentStatus.ACTIVE,
                    Agent.storage.is_not(None),
                    Agent.last_heartbeat_at >= stale,
                )
                .order_by(Agent.role != "primary", Agent.name)
            )
        ]
    mail_used, mail_quota = (
        await db.execute(
            scoped(
                select(
                    func.coalesce(func.sum(Account.used_bytes), 0),
                    func.coalesce(func.sum(Account.quota_bytes), 0),
                ).where(live),
                Account.domain_id,
            )
        )
    ).one()
    cfg = await monitoring.load_settings(db)
    nearly_full = await db.scalar(
        scoped(
            select(func.count())
            .select_from(Account)
            .where(live, monitoring.nearly_full(cfg.mailbox_alert_percent, cfg.mailbox_alert_gb)),
            Account.domain_id,
        )
    )
    expiring = await db.scalar(
        scoped(
            select(func.count())
            .select_from(Account)
            .where(
                Account.status.in_([AccountStatus.ACTIVE, AccountStatus.LOCKED]),
                monitoring.password_expiring(cfg.password_alert_days, now),
            ),
            Account.domain_id,
        )
    )
    archive = await summary_for(db, scope)
    return Dashboard(
        server_version=version_info.server_version(),
        agent_package=agent_package,
        agent_versions=agent_versions,
        passwords_expiring=int(expiring or 0),
        password_alert_days=cfg.password_alert_days,
        password_filter=monitoring.password_filter(cfg.password_alert_days, now),
        services_down=services_down,
        maintenance_until=await maintenance.active_until(db, datetime.now(UTC)),
        blacklisted=listed,
        carbonio_update=carbonio_update,
        carbonio_servers=sorted(
            carbonio_servers, key=lambda s: (s["role"] != "primary", s["agent"])
        ),
        carbonio_versions_differ=len(
            {s["core_version"] for s in carbonio_servers if s["core_version"]}
        )
        > 1,
        stuck_mail=stuck_mail,
        mail_queue_total=queue_total,
        archived_messages=archive.messages,
        archived_bytes=archive.bytes,
        archived_removed_bytes=archive.removed_bytes,
        mail_used_bytes=int(mail_used or 0),
        mail_quota_bytes=int(mail_quota or 0),
        mailboxes_nearly_full=int(nearly_full or 0),
        mailbox_alert_percent=cfg.mailbox_alert_percent,
        accounts=accounts or 0,
        protected_24h=protected or 0,
        never_backed_up=never or 0,
        partial_last=partial or 0,
        jobs_queued=queued or 0,
        jobs_running=running or 0,
        jobs_failed_24h=failed or 0,
        jobs_recovered_24h=recovered or 0,
        standby=await standby.summary(db, now) if scope is None else None,
        admins_without_2fa=await security_policy.admins_without_2fa(db)
        if principal.access.allows(Permission.SETTINGS_MANAGE, None)
        else None,
        stored_bytes=int(stored or 0),
        agents_active=agents_active,
        last_agent_heartbeat=last_heartbeat,
        storage=storage,
        server_disk_alerts=[
            {"agent": st["agent"], **problem}
            for st in storage
            if (problem := monitoring.server_disk_problems(cfg, st.get("mail_store")))
        ],
    )
