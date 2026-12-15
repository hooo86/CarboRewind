"""``/api/server-backup``: encrypted backup of the CarboRewind server (super administrators).

See :mod:`carborewind_api.server_backup`. The private key is returned once, when it is
created, and never stored: only its public half is kept to encrypt the archives.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel, ConfigDict, Field, field_validator
from sqlalchemy import select

from .. import audit, server_backup, storage_settings
from ..authz import Permission
from ..db.models import Job, JobKind, Outcome
from ..scheduling import Cron, CronError, zone
from .deps import DbSession, Principal, client_ip, require

router = APIRouter(prefix="/api/server-backup", tags=["server backup"])

Admin = Annotated[Principal, Depends(require(Permission.SETTINGS_MANAGE))]


class RunOut(BaseModel):
    id: uuid.UUID
    status: str
    created_at: datetime
    finished_at: datetime | None
    error: str | None
    file: str | None = None
    bytes: int | None = None
    sha256: str | None = None
    location: str | None = None
    manual: bool = False


class ServerBackupOut(BaseModel):
    enabled: bool
    schedule: str
    timezone: str
    keep: int
    key_set: bool
    key_id: str | None
    key_created_at: datetime | None
    last: dict[str, Any] | None
    next_run: datetime | None
    copy2: bool
    runs: list[RunOut]


async def _out(db: DbSession) -> ServerBackupOut:
    cfg = await server_backup.load_settings(db)
    next_run = None
    if cfg.enabled and cfg.public_key:
        try:
            nxt = Cron.parse(cfg.schedule).next_slot(datetime.now(UTC), zone(cfg.timezone))
            next_run = nxt.astimezone(UTC) if nxt else None
        except CronError:
            next_run = None
    jobs = await db.scalars(
        select(Job)
        .where(Job.kind == JobKind.SERVER_BACKUP)
        .order_by(Job.created_at.desc())
        .limit(15)
    )
    storage = await storage_settings.load(db)
    return ServerBackupOut(
        enabled=cfg.enabled,
        schedule=cfg.schedule,
        timezone=cfg.timezone,
        keep=cfg.keep,
        key_set=bool(cfg.public_key),
        key_id=cfg.key_id,
        key_created_at=(datetime.fromisoformat(cfg.key_created_at) if cfg.key_created_at else None),
        last=cfg.last,
        next_run=next_run,
        copy2=storage.copy is not None,
        runs=[
            RunOut(
                id=j.id,
                status=j.status.value,
                created_at=j.created_at,
                finished_at=j.finished_at,
                error=j.error,
                file=(j.progress or {}).get("file") or j.params.get("name"),
                bytes=(j.progress or {}).get("bytes"),
                sha256=(j.progress or {}).get("sha256"),
                location=(j.progress or {}).get("location"),
                manual=j.created_by is not None,
            )
            for j in jobs
        ],
    )


async def _audit(
    db: DbSession, principal: Principal, request: Request, action: str, **details: object
) -> None:
    await audit.record(
        db,
        action=action,
        outcome=Outcome.SUCCESS,
        actor_id=str(principal.user.id),
        actor_name=principal.user.username,
        target_type="server",
        target_id="carborewind",
        source_ip=client_ip(request),
        details=details or None,
    )


@router.get("", response_model=ServerBackupOut)
async def get_server_backup(principal: Admin, db: DbSession) -> ServerBackupOut:
    return await _out(db)


class SettingsIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    enabled: bool = False
    schedule: str = Field(default="20 2 * * *", max_length=100)
    timezone: str = Field(default="UTC", max_length=64)
    keep: int = Field(default=14, ge=1, le=365)

    @field_validator("schedule")
    @classmethod
    def _cron(cls, value: str) -> str:
        try:
            Cron.parse(value)
        except CronError as exc:
            raise ValueError(str(exc)) from exc
        return value.strip()

    @field_validator("timezone")
    @classmethod
    def _tz(cls, value: str) -> str:
        try:
            zone(value)
        except CronError as exc:
            raise ValueError(str(exc)) from exc
        return value


@router.put("", response_model=ServerBackupOut)
async def update_server_backup(
    body: SettingsIn, principal: Admin, db: DbSession, request: Request
) -> ServerBackupOut:
    cfg = await server_backup.load_settings(db)
    if body.enabled and not cfg.public_key:
        raise HTTPException(status.HTTP_409_CONFLICT, "create the encryption key first")
    if body.enabled and (not cfg.enabled or body.schedule != cfg.schedule):
        cfg.last_slot = None  # starts at the next slot, not at once
    cfg.enabled, cfg.schedule, cfg.timezone, cfg.keep = (
        body.enabled,
        body.schedule,
        body.timezone,
        body.keep,
    )
    await server_backup.save_settings(db, cfg)
    await _audit(db, principal, request, "server_backup.settings", **body.model_dump())
    return await _out(db)


class KeyOut(BaseModel):
    # Shown once; CarboRewind keeps only the public half.
    private_key: str
    key_id: str


@router.post("/key", response_model=KeyOut)
async def create_key(principal: Admin, db: DbSession, request: Request) -> KeyOut:
    """A new key pair: archives made from now on need this private key to be restored
    (older archives still need the key they were made with)."""
    private, public, key_id = server_backup.new_key()
    cfg = await server_backup.load_settings(db)
    previous = cfg.key_id
    cfg.public_key, cfg.key_id = public, key_id
    cfg.key_created_at = datetime.now(UTC).isoformat()
    await server_backup.save_settings(db, cfg)
    await _audit(db, principal, request, "server_backup.key", key_id=key_id, previous=previous)
    return KeyOut(private_key=private, key_id=key_id)


@router.post("/run", response_model=RunOut, status_code=status.HTTP_202_ACCEPTED)
async def run_now(principal: Admin, db: DbSession, request: Request) -> RunOut:
    cfg = await server_backup.load_settings(db)
    try:
        job = await server_backup.enqueue(db, cfg, principal.user.id)
    except server_backup.ServerBackupError as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, str(exc)) from exc
    await _audit(db, principal, request, "server_backup.run", job=str(job.id))
    return RunOut(
        id=job.id,
        status=job.status.value,
        created_at=job.created_at,
        finished_at=None,
        error=None,
        file=job.params.get("name"),
        manual=True,
    )
