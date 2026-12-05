"""``/api/rebuild``: rebuild the Carbonio server on a new VM (super administrators).

See :mod:`carborewind_api.rebuild`. The SSH password and the repository key are never
returned, logged or audited; they are kept encrypted until the scheduler starts the run.
"""

from __future__ import annotations

import asyncio
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel, ConfigDict, Field, SecretStr

from .. import audit, rebuild
from ..authz import Permission
from ..db.models import Outcome
from .deps import AppSettings, DbSession, Principal, client_ip, require

router = APIRouter(prefix="/api/rebuild", tags=["rebuild"])

Admin = Annotated[Principal, Depends(require(Permission.SETTINGS_MANAGE))]
BUSY = ("queued", "running")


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
        target_id=str(details.get("ip") or "carbonio"),
        source_ip=client_ip(request),
        details=details or None,
    )


def _public(state: dict[str, Any]) -> dict[str, Any]:
    return {k: v for k, v in state.items() if k not in ("password", "key")}


@router.get("")
async def get_rebuild(principal: Admin, db: DbSession, settings: AppSettings) -> dict[str, Any]:
    state = await rebuild.load(db)
    if state.get("status") in ("running", "ready"):
        state["progress"] = await rebuild.replay_progress(db)
    return {
        "state": _public(state),
        "defaults": await rebuild.defaults(db, settings),
        "steps": [{"id": s, "label": label} for s, label in rebuild.STEPS],
    }


class Access(BaseModel):
    model_config = ConfigDict(extra="forbid")

    ip: str = Field(max_length=64)
    port: int = Field(default=22, ge=1, le=65535)
    username: str = Field(default="root", max_length=32)
    password: SecretStr = Field(min_length=1, max_length=256)


def _validated(body: Access) -> tuple[str, str]:
    try:
        return rebuild.check_ip(body.ip), rebuild.check_username(body.username)
    except rebuild.RebuildError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, str(exc)) from exc


@router.post("/check")
async def check(body: Access, principal: Admin, db: DbSession, request: Request) -> dict[str, Any]:
    """Connect once: host key fingerprint (to confirm), system, memory, disk."""
    ip, username = _validated(body)
    try:
        result = await asyncio.to_thread(
            rebuild.probe, ip, body.port, username, body.password.get_secret_value()
        )
    except rebuild.RebuildError as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, str(exc)) from exc
    await _audit(
        db, principal, request, "rebuild.check", ip=ip, user=username, key=result["fingerprint"]
    )
    return result


class StartIn(Access):
    hostname: str = Field(max_length=253)
    api_ip: str | None = Field(default=None, max_length=64)
    fingerprint: str = Field(min_length=10, max_length=100)
    repository_key: SecretStr = Field(min_length=10, max_length=200)
    packages: list[str] | None = Field(default=None, max_length=100)


@router.post("/start", status_code=status.HTTP_202_ACCEPTED)
async def start(
    body: StartIn, principal: Admin, db: DbSession, settings: AppSettings, request: Request
) -> dict[str, Any]:
    """Queue the rebuild; the scheduler starts it within a minute."""
    ip, username = _validated(body)
    state = await rebuild.load(db)
    if state.get("status") in BUSY:
        raise HTTPException(status.HTTP_409_CONFLICT, "a rebuild is already in progress")
    defaults = await rebuild.defaults(db, settings)
    if not defaults["storage_ready"]:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            "the backups are not on a NAS (Paramètres → Stockage): nothing to rebuild from",
        )
    try:
        target = rebuild.Target(
            ip=ip,
            port=body.port,
            username=username,
            hostname=rebuild.check_hostname(body.hostname),
            api_ip=rebuild.check_ip(body.api_ip) if body.api_ip else None,
            fingerprint=body.fingerprint.strip(),
            packages=rebuild.check_packages(body.packages or rebuild.DEFAULT_PACKAGES),
        )
        key = rebuild.check_key(body.repository_key.get_secret_value())
        await rebuild.store_secrets(db, settings, body.password.get_secret_value(), key)
    except rebuild.RebuildError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, str(exc)) from exc
    state = rebuild.initial_state(target, principal.user.username)
    await rebuild.save(db, state)
    await _audit(
        db, principal, request, "rebuild.start", ip=ip, user=username, hostname=target.hostname
    )
    return {"state": _public(state)}


class ResumeIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    password: SecretStr = Field(min_length=1, max_length=256)
    # Needed again only while the agent is not installed yet.
    repository_key: SecretStr | None = Field(default=None, max_length=200)


@router.post("/resume", status_code=status.HTTP_202_ACCEPTED)
async def resume(
    body: ResumeIn, principal: Admin, db: DbSession, settings: AppSettings, request: Request
) -> dict[str, Any]:
    """Start again at the step that did not finish (the finished ones are skipped)."""
    state = await rebuild.load(db)
    if state.get("status") not in ("failed", "interrupted", "cancelled"):
        raise HTTPException(status.HTTP_409_CONFLICT, "nothing to resume")
    try:
        key = (
            rebuild.check_key(body.repository_key.get_secret_value())
            if body.repository_key and body.repository_key.get_secret_value().strip()
            else None
        )
        await rebuild.store_secrets(db, settings, body.password.get_secret_value(), key)
    except rebuild.RebuildError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, str(exc)) from exc
    for entry in state.get("steps", {}).values():
        if entry.get("status") in ("failed", "running"):
            entry["status"], entry["error"] = "pending", None
    state["status"], state["error"] = "queued", None
    await rebuild.save(db, state)
    await _audit(db, principal, request, "rebuild.resume", ip=state["target"]["ip"])
    return {"state": _public(state)}


@router.post("/cancel")
async def cancel(principal: Admin, db: DbSession, request: Request) -> dict[str, Any]:
    """Stop after the step in progress (a running command on the VM is not killed)."""
    state = await rebuild.load(db)
    if state.get("status") not in ("queued", "running", "ready"):
        raise HTTPException(status.HTTP_409_CONFLICT, "nothing to cancel")
    state["status"], state["error"] = "cancelled", "cancelled from the interface"
    await rebuild.drop_secrets(db)
    await rebuild.save(db, state)
    await _audit(db, principal, request, "rebuild.cancel")
    return {"state": _public(state)}


@router.post("/finish")
async def finish(principal: Admin, db: DbSession, request: Request) -> dict[str, Any]:
    """Forget the rebuild (after the switch-over, or to start again from scratch)."""
    state = await rebuild.load(db)
    if state.get("status") in BUSY:
        raise HTTPException(status.HTTP_409_CONFLICT, "cancel the rebuild first")
    await rebuild.drop_secrets(db)
    await rebuild.save(db, {"status": "idle"})
    await _audit(db, principal, request, "rebuild.finish", previous=state.get("status"))
    return {"state": {"status": "idle"}}
