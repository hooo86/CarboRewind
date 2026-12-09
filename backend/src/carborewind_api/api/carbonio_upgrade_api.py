"""``/api/carbonio-upgrade``: update Carbonio CE on a server over root SSH (administrators).

See :mod:`carborewind_api.carbonio_upgrade`. The root password is never returned, logged or
audited; it is kept encrypted until the scheduler starts the run.
"""

from __future__ import annotations

import asyncio
import uuid
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel, ConfigDict, Field, SecretStr
from sqlalchemy import select

from .. import agent_update, audit, carbonio_upgrade, standby
from ..authz import Permission
from ..db.models import Agent, AgentStatus, Outcome
from ..rebuild import RebuildError, check_username
from .deps import AppSettings, DbSession, Principal, client_ip, require

router = APIRouter(prefix="/api/carbonio-upgrade", tags=["carbonio-upgrade"])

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


@router.get("")
async def get_upgrade(principal: Admin, db: DbSession, settings: AppSettings) -> dict[str, Any]:
    agents = list(
        await db.scalars(
            select(Agent).where(Agent.status == AgentStatus.ACTIVE).order_by(Agent.name)
        )
    )
    package = agent_update.published()
    return {
        "state": await carbonio_upgrade.load(db),
        "steps": [{"id": s, "label": label} for s, label in carbonio_upgrade.STEPS],
        "agents": [
            {
                "id": str(a.id),
                "name": a.name,
                "hostname": a.hostname,
                "role": a.role,
                "version": a.version,
                "carbonio_update": (a.services or {}).get("carbonio_update"),
            }
            for a in agents
        ],
        "agent_package": package["version"] if package else None,
        "custom": [name for name, _ in carbonio_upgrade.custom_packages()],
        "stale_accounts": await carbonio_upgrade.stale_accounts(db),
        "replication": (await standby.load(db)).enabled,
        # Goes into /root/.ssh/authorized_keys of the Carbonio servers: no root password.
        "ssh_public_key": carbonio_upgrade.ssh_public_key(settings),
    }


class Access(BaseModel):
    model_config = ConfigDict(extra="forbid")

    ip: str = Field(max_length=64)
    port: int = Field(default=22, ge=1, le=65535)
    # root, or an account that can use sudo (hb86): then its password is needed for sudo.
    username: str = Field(default="root", max_length=32)
    # Empty: the SSH key of CarboRewind (root login by password is often refused).
    password: SecretStr = Field(default=SecretStr(""), max_length=256)


def _username(body: Access) -> str:
    try:
        name = check_username(body.username.strip() or "root")
    except RebuildError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, str(exc)) from exc
    if name != "root" and not body.password.get_secret_value():
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            f"the password of {name} is needed: sudo asks for it",
        )
    return name


def _ip(value: str) -> str:
    try:
        return carbonio_upgrade.check_target_ip(value)
    except carbonio_upgrade.UpgradeError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, str(exc)) from exc


@router.post("/check")
async def check(
    body: Access, principal: Admin, db: DbSession, settings: AppSettings, request: Request
) -> dict[str, Any]:
    """Connect once as root: host key (to confirm), version, updates on offer."""
    ip = _ip(body.ip)
    username = _username(body)
    password = body.password.get_secret_value()
    key = carbonio_upgrade.ssh_key(settings)
    if not password and key is None:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            "no root password and no SSH key on this server: re-run install-server.sh",
        )
    try:
        result = await asyncio.to_thread(
            carbonio_upgrade.probe, ip, body.port, password, key, username
        )
    except RebuildError as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, str(exc)) from exc
    await _audit(
        db,
        principal,
        request,
        "carbonio_upgrade.check",
        ip=ip,
        user=username,
        key=result["fingerprint"],
    )
    return result


class StartIn(Access):
    fingerprint: str = Field(min_length=10, max_length=100)
    agent_id: uuid.UUID | None = None
    reboot: bool = True
    agent: bool = True
    custom: bool = True
    snapshot_taken: bool = False


@router.post("/start", status_code=status.HTTP_202_ACCEPTED)
async def start(
    body: StartIn, principal: Admin, db: DbSession, settings: AppSettings, request: Request
) -> dict[str, Any]:
    """Queue the update; the scheduler starts it within a minute."""
    ip = _ip(body.ip)
    username = _username(body)
    if (await carbonio_upgrade.load(db)).get("status") in BUSY:
        raise HTTPException(status.HTTP_409_CONFLICT, "an update is already in progress")
    if not body.snapshot_taken:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            "take a snapshot of the VM first: it is the only complete way back",
        )
    if not body.password.get_secret_value() and carbonio_upgrade.ssh_key(settings) is None:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            "no root password and no SSH key on this server: re-run install-server.sh",
        )
    if body.agent and agent_update.published() is None:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            "no agent package on this server: re-run install-server.sh, or untick the agent",
        )
    if body.agent_id is not None:
        agent = await db.get(Agent, body.agent_id)
        if agent is None or agent.status is not AgentStatus.ACTIVE:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "agent not found")
    target = carbonio_upgrade.Target(
        ip=ip,
        port=body.port,
        fingerprint=body.fingerprint.strip(),
        agent_id=str(body.agent_id) if body.agent_id else None,
        reboot=body.reboot,
        agent=body.agent,
        custom=body.custom,
        username=username,
    )
    try:
        await carbonio_upgrade.store_secret(db, settings, body.password.get_secret_value())
    except carbonio_upgrade.UpgradeError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, str(exc)) from exc
    state = carbonio_upgrade.initial_state(target, principal.user.username)
    await carbonio_upgrade.save(db, state)
    await _audit(
        db,
        principal,
        request,
        "carbonio_upgrade.start",
        ip=ip,
        user=username,
        reboot=body.reboot,
        agent=body.agent,
        custom=body.custom,
    )
    return {"state": state}


class ResumeIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    password: SecretStr = Field(default=SecretStr(""), max_length=256)


@router.post("/resume", status_code=status.HTTP_202_ACCEPTED)
async def resume(
    body: ResumeIn, principal: Admin, db: DbSession, settings: AppSettings, request: Request
) -> dict[str, Any]:
    """Start again at the step that did not finish (the finished ones are skipped)."""
    state = await carbonio_upgrade.load(db)
    if state.get("status") not in ("failed", "interrupted", "cancelled"):
        raise HTTPException(status.HTTP_409_CONFLICT, "nothing to resume")
    user = state.get("target", {}).get("username", "root")
    if user != "root" and not body.password.get_secret_value():
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            f"the password of {user} is needed: sudo asks for it",
        )
    try:
        await carbonio_upgrade.store_secret(db, settings, body.password.get_secret_value())
    except carbonio_upgrade.UpgradeError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, str(exc)) from exc
    for entry in state.get("steps", {}).values():
        if entry.get("status") in ("failed", "running"):
            entry["status"], entry["error"] = "pending", None
    state["status"], state["error"] = "queued", None
    await carbonio_upgrade.save(db, state)
    await _audit(db, principal, request, "carbonio_upgrade.resume", ip=state["target"]["ip"])
    return {"state": state}


@router.post("/cancel")
async def cancel(principal: Admin, db: DbSession, request: Request) -> dict[str, Any]:
    """Stop after the step in progress (a command running on the server is not killed)."""
    state = await carbonio_upgrade.load(db)
    if state.get("status") not in BUSY:
        raise HTTPException(status.HTTP_409_CONFLICT, "nothing to cancel")
    state["status"], state["error"] = "cancelled", "cancelled from the interface"
    await carbonio_upgrade.drop_secrets(db)
    await carbonio_upgrade.save(db, state)
    await _audit(db, principal, request, "carbonio_upgrade.cancel")
    return {"state": state}


@router.post("/finish")
async def finish(principal: Admin, db: DbSession, request: Request) -> dict[str, Any]:
    """Forget the update; puts the standby replication back if it was suspended."""
    state = await carbonio_upgrade.load(db)
    if state.get("status") in BUSY:
        raise HTTPException(status.HTTP_409_CONFLICT, "cancel the update first")
    if state.get("replication_paused"):
        cfg = await standby.load(db)
        await standby.save(db, standby.StandbyConfig(True, cfg.interval_minutes))
    await carbonio_upgrade.drop_secrets(db)
    await carbonio_upgrade.save(db, {"status": "idle"})
    await _audit(db, principal, request, "carbonio_upgrade.finish", previous=state.get("status"))
    return {"state": {"status": "idle"}}
