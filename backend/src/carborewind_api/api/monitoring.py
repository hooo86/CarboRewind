"""``/api/monitoring``: health of the backups (global administrators).

``overview``: storage trend and saturation forecast, accounts at risk, copy 2 lag,
integrity checks, failed jobs, agents. ``settings``: thresholds and the integrity schedule.
``verify``: run an integrity check now. Prometheus metrics are at ``/metrics``.
"""

from __future__ import annotations

import ipaddress
import re
import uuid
from dataclasses import asdict
from datetime import UTC, datetime, timedelta
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel, ConfigDict, Field, field_validator
from sqlalchemy import func, select

from .. import (
    agent_tuning,
    audit,
    blacklist,
    job_failures,
    mail_queue,
    monitoring,
    restore_test,
    server_cert,
)
from ..authz import Permission
from ..db.models import Account, AccountStatus, Agent, AgentStatus, Job, Outcome
from ..scheduling import Cron, CronError, zone
from .deps import AppSettings, CurrentPrincipal, DbSession, Principal, client_ip, require

router = APIRouter(prefix="/api/monitoring", tags=["monitoring"])

Admin = Annotated[Principal, Depends(require(Permission.SETTINGS_MANAGE))]


class SettingsIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    stale_hours: int = Field(default=24, ge=1, le=24 * 60)
    replica_max_lag_hours: int = Field(default=24, ge=1, le=24 * 60)
    integrity_enabled: bool = True
    integrity_cron: str = Field(default="30 3 * * 0", max_length=128)
    integrity_sample: float = Field(default=0.1, gt=0, le=1)
    integrity_timezone: str = Field(default="UTC", max_length=64)
    mailbox_alert_percent: int = Field(default=90, ge=0, le=100)
    mailbox_alert_gb: float = Field(default=0.0, ge=0, le=100_000)
    service_down_reports: int = Field(default=2, ge=1, le=60)
    mail_queue_alert: int = Field(default=200, ge=0, le=1_000_000)
    password_alert_days: int = Field(default=7, ge=0, le=365)
    server_disk_alert_percent: int = Field(default=85, ge=0, le=100)
    server_log_alert_gb: float = Field(default=20.0, ge=0, le=100_000)

    @field_validator("integrity_cron")
    @classmethod
    def _cron(cls, value: str) -> str:
        try:
            Cron.parse(value)
        except CronError as exc:
            raise ValueError(str(exc)) from exc
        return value

    @field_validator("integrity_timezone")
    @classmethod
    def _zone(cls, value: str) -> str:
        try:
            zone(value)
        except CronError as exc:
            raise ValueError(str(exc)) from exc
        return value


class Overview(BaseModel):
    settings: SettingsIn
    storage: list[dict[str, Any]]
    # Mail received and sent over 30 days: the consumption the forecast is based on.
    mail_volume: dict[str, Any] | None = None
    at_risk: dict[str, dict[str, Any]]
    replica: dict[str, Any] | None
    integrity: dict[str, Any]
    next_integrity_at: datetime | None
    jobs_failed_24h: dict[str, int]
    agents: list[dict[str, Any]]
    services: list[dict[str, Any]] = Field(default_factory=list)
    metrics_token_configured: bool


def _settings_out(cfg: monitoring.MonitoringSettings) -> SettingsIn:
    return SettingsIn(
        **{k: v for k, v in monitoring.asdict(cfg).items() if k in SettingsIn.model_fields}
    )


@router.get("/overview", response_model=Overview)
async def overview(principal: Admin, db: DbSession, settings: AppSettings) -> Overview:
    cfg = await monitoring.load_settings(db)
    now = datetime.now(UTC)
    failed = dict(
        (kind.value, int(count))
        for kind, count in await db.execute(
            select(Job.kind, func.count())
            .where(job_failures.unresolved(), Job.finished_at > now - timedelta(hours=24))
            .group_by(Job.kind)
        )
    )
    active = list(
        await db.scalars(
            select(Agent).where(Agent.status == AgentStatus.ACTIVE).order_by(Agent.name)
        )
    )
    services = [v for a in active if (v := monitoring.services_view(a, now)) is not None]
    agents = [
        {
            "name": a.name,
            "version": a.version,
            "last_heartbeat_at": a.last_heartbeat_at,
            "cert_not_after": a.cert_not_after,
            "mail_reported_at": ((a.storage or {}).get("mail") or {}).get("reported_at"),
        }
        for a in active
    ]
    nxt = None
    if cfg.integrity_enabled:
        try:
            nxt = Cron.parse(cfg.integrity_cron).next_slot(now, zone(cfg.integrity_timezone))
        except CronError:
            nxt = None
    mail = await monitoring.mail_volume(db)
    return Overview(
        settings=_settings_out(cfg),
        storage=await monitoring.storage_trend(db, mail=mail),
        mail_volume=mail,
        at_risk=await monitoring.accounts_at_risk(
            db,
            cfg.stale_hours,
            quota_percent=cfg.mailbox_alert_percent,
            quota_gb=cfg.mailbox_alert_gb,
            password_days=cfg.password_alert_days,
        ),
        replica=await monitoring.replica_status(db, cfg.replica_max_lag_hours),
        integrity=await monitoring.integrity_status(db),
        next_integrity_at=nxt.astimezone(UTC) if nxt else None,
        jobs_failed_24h=failed,
        agents=agents,
        services=services,
        metrics_token_configured=settings.metrics_token is not None,
    )


@router.put("/settings", response_model=SettingsIn)
async def put_settings(
    body: SettingsIn, principal: Admin, db: DbSession, request: Request
) -> SettingsIn:
    cfg = await monitoring.load_settings(db)
    for key, value in body.model_dump().items():
        setattr(cfg, key, value)
    await monitoring.save_settings(db, cfg)
    await audit.record(
        db,
        action="monitoring.settings",
        outcome=Outcome.SUCCESS,
        actor_id=str(principal.user.id),
        actor_name=principal.user.username,
        source_ip=client_ip(request),
        details=body.model_dump(),
    )
    return _settings_out(cfg)


class VerifyIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    target: Literal["primary", "replica"] = "primary"
    sample: float = Field(default=1.0, gt=0, le=1)


class VerifyOut(BaseModel):
    queued: bool
    job_id: str | None


@router.post("/verify", response_model=VerifyOut, status_code=status.HTTP_202_ACCEPTED)
async def verify_now(
    body: VerifyIn, principal: Admin, db: DbSession, request: Request
) -> VerifyOut:
    if body.target == "replica" and (await monitoring.storage_settings.load(db)).copy is None:
        raise HTTPException(status.HTTP_409_CONFLICT, "copy 02 is not configured")
    job = await monitoring.queue_verify(db, body.target, body.sample, principal.user.id)
    await audit.record(
        db,
        action="integrity.verify_request",
        outcome=Outcome.SUCCESS,
        actor_id=str(principal.user.id),
        actor_name=principal.user.username,
        source_ip=client_ip(request),
        details={**body.model_dump(), "queued": job is not None},
    )
    return VerifyOut(queued=job is not None, job_id=str(job.id) if job else None)


# ------------------------------------------------------------------ blacklists (DNSBL)


class BlacklistSettingsIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    enabled: bool = False
    ips: list[str] = Field(default_factory=list, max_length=50)
    zones: list[str] = Field(default_factory=lambda: list(blacklist.DEFAULT_ZONES), max_length=30)
    interval_minutes: int = Field(default=60, ge=15, le=24 * 60)

    @field_validator("ips")
    @classmethod
    def _ips(cls, value: list[str]) -> list[str]:
        out = []
        for ip in value:
            try:
                address = ipaddress.ip_address(ip.strip())
            except ValueError as exc:
                raise ValueError(f"invalid address {ip!r}") from exc
            if address.is_private or address.is_loopback:
                raise ValueError(f"{ip} is not a public address: lists only know public ones")
            out.append(str(address))
        return sorted(set(out))

    @field_validator("zones")
    @classmethod
    def _zones(cls, value: list[str]) -> list[str]:
        out = []
        for name in value:
            clean = name.strip().strip(".").lower()
            if not re.fullmatch(r"([a-z0-9-]{1,63}\.)+[a-z]{2,63}", clean):
                raise ValueError(f"invalid list zone {name!r}")
            if clean in blacklist.DEAD_ZONES:
                raise ValueError(f"{clean}: list shut down ({blacklist.DEAD_ZONES[clean]})")
            out.append(clean)
        return list(dict.fromkeys(out))


class BlacklistOut(BaseModel):
    settings: BlacklistSettingsIn
    checked_at: str | None
    results: list[dict[str, Any]]


async def _blacklist_out(db: DbSession) -> BlacklistOut:
    cfg = await blacklist.load_settings(db)
    status_ = await blacklist.load_status(db)
    return BlacklistOut(
        settings=BlacklistSettingsIn(**asdict(cfg)),
        checked_at=status_.get("checked_at"),
        results=status_.get("results", []),
    )


@router.get("/blacklist", response_model=BlacklistOut)
async def get_blacklist(principal: Admin, db: DbSession) -> BlacklistOut:
    return await _blacklist_out(db)


@router.put("/blacklist", response_model=BlacklistOut)
async def put_blacklist(
    body: BlacklistSettingsIn, principal: Admin, db: DbSession, request: Request
) -> BlacklistOut:
    if body.enabled and not body.ips:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "add at least one address")
    await blacklist.save_settings(db, blacklist.BlacklistSettings(**body.model_dump()))
    await audit.record(
        db,
        action="settings.blacklist",
        outcome=Outcome.SUCCESS,
        actor_id=str(principal.user.id),
        actor_name=principal.user.username,
        source_ip=client_ip(request),
        details=body.model_dump(),
    )
    return await _blacklist_out(db)


@router.post("/blacklist/check", response_model=BlacklistOut)
async def check_blacklist(principal: Admin, db: DbSession) -> BlacklistOut:
    """Check now (a few seconds), whatever the interval."""
    cfg = await blacklist.load_settings(db)
    if not cfg.ips:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "no address to check")
    await blacklist.run_check(db, datetime.now(UTC))
    return await _blacklist_out(db)


# ------------------------------------------------------------------ restore tests


class RestoreTestIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    enabled: bool = False
    schedule: str = Field(default="45 3 * * 6", max_length=128)
    timezone: str = Field(default="UTC", max_length=64)
    target_account_id: uuid.UUID | None = None
    messages: int = Field(default=20, ge=1, le=500)
    cleanup: bool = True

    @field_validator("schedule")
    @classmethod
    def _cron(cls, value: str) -> str:
        try:
            Cron.parse(value)
        except CronError as exc:
            raise ValueError(str(exc)) from exc
        return " ".join(value.split())

    @field_validator("timezone")
    @classmethod
    def _zone(cls, value: str) -> str:
        try:
            zone(value)
        except CronError as exc:
            raise ValueError(str(exc)) from exc
        return value


class RestoreTestOut(BaseModel):
    settings: RestoreTestIn
    target_email: str | None
    history: list[dict[str, Any]]


async def _restore_test_out(db: DbSession) -> RestoreTestOut:
    cfg = await restore_test.load(db)
    target = (
        await db.get(Account, uuid.UUID(cfg.target_account_id)) if cfg.target_account_id else None
    )
    fields = {k: v for k, v in asdict(cfg).items() if k in RestoreTestIn.model_fields}
    return RestoreTestOut(
        settings=RestoreTestIn(**fields),
        target_email=target.email if target else None,
        history=await restore_test.history(db),
    )


@router.get("/restore-tests", response_model=RestoreTestOut)
async def get_restore_tests(principal: Admin, db: DbSession) -> RestoreTestOut:
    return await _restore_test_out(db)


@router.put("/restore-tests", response_model=RestoreTestOut)
async def put_restore_tests(
    body: RestoreTestIn, principal: Admin, db: DbSession, request: Request
) -> RestoreTestOut:
    if body.target_account_id is not None:
        target = await db.get(Account, body.target_account_id)
        if target is None or target.status is AccountStatus.DELETED:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "unknown test mailbox")
    elif body.enabled:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "choose the test mailbox")
    current = await restore_test.load(db)
    cfg = restore_test.RestoreTestSettings(
        **{**body.model_dump(mode="json")},
        last_slot=current.last_slot if current.enabled and body.enabled else None,
    )
    await restore_test.save(db, cfg)
    await audit.record(
        db,
        action="settings.restore_test",
        outcome=Outcome.SUCCESS,
        actor_id=str(principal.user.id),
        actor_name=principal.user.username,
        source_ip=client_ip(request),
        details=body.model_dump(mode="json"),
    )
    return await _restore_test_out(db)


@router.post("/restore-tests/run", response_model=RestoreTestOut, status_code=202)
async def run_restore_test(principal: Admin, db: DbSession) -> RestoreTestOut:
    cfg = await restore_test.load(db)
    try:
        await restore_test.enqueue(db, cfg, datetime.now(UTC), principal.user.id)
    except restore_test.RestoreTestError as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, str(exc)) from exc
    return await _restore_test_out(db)


# ------------------------------------------------------------------ mail queue


class QueueActionIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    agent_id: uuid.UUID
    op: Literal["requeue", "hold", "release", "delete", "flush"]
    queue: Literal["deferred", "hold", "active", "incoming"] | None = None
    ids: list[str] = Field(default_factory=list, max_length=mail_queue.MAX_IDS)
    server: str | None = Field(default=None, max_length=255)
    # Deleting messages cannot be undone: the interface asks to type how many.
    confirm: int | None = None

    @field_validator("ids")
    @classmethod
    def _ids(cls, value: list[str]) -> list[str]:
        for item in value:
            if not re.fullmatch(r"[0-9A-Za-z]{5,32}", item):
                raise ValueError(f"invalid queue id {item!r}")
        return list(dict.fromkeys(value))


@router.get("/queue")
async def get_queue(principal: Admin, db: DbSession) -> list[dict[str, Any]]:
    """Messages waiting in the MTA queues of each agent, pending and recent actions."""
    agents = await db.scalars(
        select(Agent).where(Agent.status == AgentStatus.ACTIVE).order_by(Agent.name)
    )
    return [mail_queue.view(a) for a in agents if a.services]


@router.post("/queue/actions", status_code=status.HTTP_202_ACCEPTED)
async def queue_action(
    body: QueueActionIn, principal: Admin, db: DbSession, request: Request
) -> dict[str, Any]:
    """Ask the agent to requeue / hold / release / delete messages, or flush the queue."""
    agent = await db.get(Agent, body.agent_id, with_for_update=True)
    if agent is None or agent.status != AgentStatus.ACTIVE:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "agent not found")
    if body.op != "flush" and (not body.queue or not body.ids):
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "queue and ids required")
    if body.op == "delete" and body.confirm != len(body.ids):
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            "confirm the deletion with the number of messages",
        )
    action = mail_queue.request(
        agent,
        body.op,
        None if body.op == "flush" else body.queue,
        [] if body.op == "flush" else body.ids,
        body.server,
        principal.user.username,
        datetime.now(UTC),
    )
    await audit.record(
        db,
        action=f"mail_queue.{body.op}",
        outcome=Outcome.SUCCESS,
        actor_id=str(principal.user.id),
        actor_name=principal.user.username,
        source_ip=client_ip(request),
        target_type="mail_queue",
        target_id=body.queue or "all",
        details={"agent": agent.name, "ids": action["ids"], "server": body.server},
    )
    return {"id": action["id"]}


# ------------------------------------------------------------------ automatic start, sending test


class MailTestIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    agent_id: uuid.UUID


@router.post("/mail-test", status_code=status.HTTP_202_ACCEPTED)
async def mail_test(
    body: MailTestIn, principal: Admin, db: DbSession, request: Request
) -> dict[str, Any]:
    """Ask the agent to send the test message now (internal and external addresses)."""
    agent = await db.get(Agent, body.agent_id, with_for_update=True)
    if agent is None or agent.status != AgentStatus.ACTIVE:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "agent not found")
    cfg = await agent_tuning.load(db)
    if not (cfg.mail_test_internal or cfg.mail_test_external):
        raise HTTPException(
            status.HTTP_409_CONFLICT, "set the test addresses first (Settings → Agent)"
        )
    test = {
        "id": uuid.uuid4().hex,
        "by": principal.user.username,
        "at": datetime.now(UTC).isoformat(),
        "sent_at": None,
    }
    agent.storage = {**(agent.storage or {}), "mail_test_request": test}
    await audit.record(
        db,
        action="mail_test.request",
        outcome=Outcome.SUCCESS,
        actor_id=str(principal.user.id),
        actor_name=principal.user.username,
        source_ip=client_ip(request),
        target_type="agent",
        target_id=str(agent.id),
        details={"internal": cfg.mail_test_internal, "external": cfg.mail_test_external},
    )
    return {"id": test["id"]}


# Agents that run a renewal test (certbot --dry-run) instead of a real renewal.
DRY_RUN_RELEASE = (1, 4, 0)


class CertRenewIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    agent_id: uuid.UUID
    # Test only: certbot renew --dry-run against the Let's Encrypt staging server; nothing
    # is saved, deployed nor restarted in Carbonio.
    dry_run: bool = False


@router.post("/cert-renew", status_code=status.HTTP_202_ACCEPTED)
async def cert_renew(
    body: CertRenewIn, principal: Admin, db: DbSession, request: Request
) -> dict[str, Any]:
    """Ask the agent to renew the TLS certificate now (certbot, then deployment), or only to
    test the renewal (``dry_run``)."""
    agent = await db.get(Agent, body.agent_id, with_for_update=True)
    if agent is None or agent.status != AgentStatus.ACTIVE:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "agent not found")
    release = server_cert._release(agent.version)
    if body.dry_run and release is not None and release < DRY_RUN_RELEASE:
        # An older agent ignores dry_run and runs a real renewal.
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            f"the agent ({agent.version}) is too old for a renewal test: update it to "
            f"{'.'.join(map(str, DRY_RUN_RELEASE))} or later (Standby server page)",
        )
    ask = {
        "id": uuid.uuid4().hex,
        "by": principal.user.username,
        "at": datetime.now(UTC).isoformat(),
        "sent_at": None,
        "dry_run": body.dry_run,
    }
    agent.storage = {**(agent.storage or {}), "cert_renew_request": ask}
    cfg = await agent_tuning.load(db)
    await audit.record(
        db,
        action="certificate.renew_test" if body.dry_run else "certificate.renew_request",
        outcome=Outcome.SUCCESS,
        actor_id=str(principal.user.id),
        actor_name=principal.user.username,
        source_ip=client_ip(request),
        target_type="agent",
        target_id=str(agent.id),
        details={"name": cfg.cert_name or agent.hostname},
    )
    return {"id": ask["id"]}


class PauseIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    minutes: int = Field(ge=0, le=7 * 24 * 60)  # 0 = resume now


@router.post("/autostart/pause")
async def pause_autostart(
    body: PauseIn, principal: Admin, db: DbSession, request: Request
) -> dict[str, Any]:
    """Planned work on Carbonio: no automatic start for this long (0 = resume)."""
    cfg = await agent_tuning.load(db)
    until = datetime.now(UTC) + timedelta(minutes=body.minutes) if body.minutes else None
    cfg.autostart_paused_until = until.isoformat() if until else None
    cfg.revision += 1
    await agent_tuning.save(db, cfg)
    await audit.record(
        db,
        action="autostart.pause" if until else "autostart.resume",
        outcome=Outcome.SUCCESS,
        actor_id=str(principal.user.id),
        actor_name=principal.user.username,
        source_ip=client_ip(request),
        target_type="settings",
        target_id="agent",
        details={"until": cfg.autostart_paused_until},
    )
    return {"paused_until": cfg.autostart_paused_until}


# ------------------------------------------------- HTTPS certificate of this server


@router.get("/server-certificate")
async def server_certificate(
    principal: CurrentPrincipal, db: DbSession, settings: AppSettings
) -> dict[str, Any]:
    """The certificate the proxy serves now, the Let's Encrypt renewals (Cloudflare), and
    the certificate of Carbonio on each agent (``carbonio``, ``carbonio_severity``)."""
    view = await server_cert.check(settings)
    view["severity"] = server_cert.severity(view)
    view["carbonio"] = await server_cert.carbonio_certificates(db)
    view["carbonio_severity"] = server_cert.carbonio_severity(view["carbonio"])
    return view


class ServerCertRenewIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    # A new certificate even when the current one is far from its expiry (with Let's
    # Encrypt: 5 identical certificates a week at most).
    force: bool = False


@router.post("/server-certificate/renew", status_code=status.HTTP_202_ACCEPTED)
async def server_certificate_renew(
    body: ServerCertRenewIn,
    principal: Admin,
    db: DbSession,
    settings: AppSettings,
    request: Request,
) -> dict[str, Any]:
    """Ask the acme service for a renewal attempt now, within 30 seconds (local CA or Let's
    Encrypt; ``force``: a new certificate even far from its expiry)."""
    if server_cert.tls_mode(settings) not in server_cert.RENEWABLE:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            "the certificate was given at installation (--tls-cert): renew it with "
            "install-server.sh, or switch to the local CA or to Let's Encrypt (--cloudflare)",
        )
    if server_cert.pending_request(settings.acme_dir) is not None:
        raise HTTPException(status.HTTP_409_CONFLICT, "a renewal is already requested")
    try:
        ask = server_cert.request_renewal(
            settings.acme_dir, principal.user.username, body.force, datetime.now(UTC)
        )
    except OSError as exc:
        raise HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE, f"cannot reach the acme service: {exc}"
        ) from exc
    await audit.record(
        db,
        action="server_certificate.renew_request",
        outcome=Outcome.SUCCESS,
        actor_id=str(principal.user.id),
        actor_name=principal.user.username,
        source_ip=client_ip(request),
        target_type="settings",
        target_id="server_certificate",
        details={"force": body.force},
    )
    return ask
