"""``/api/agents``: registration and revocation of agents (super-admin)."""

from __future__ import annotations

import secrets
import uuid
from datetime import UTC, datetime, timedelta
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from .. import agent_update, audit
from ..authz import Permission
from ..db.models import Agent, AgentStatus, Outcome
from ..pki import token_digest
from .deps import AppSettings, DbSession, Principal, client_ip, require

router = APIRouter(prefix="/api/agents", tags=["agents"])

Admin = Annotated[Principal, Depends(require(Permission.AGENTS_MANAGE))]


class AgentCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")
    hostname: str = Field(min_length=1, max_length=253, pattern=r"^[A-Za-z0-9.-]+$")
    # "standby": the agent of a clone kept in line for a disaster (never backs up).
    role: Literal["primary", "standby"] = "primary"


class AgentOut(BaseModel):
    id: uuid.UUID
    name: str
    hostname: str
    status: AgentStatus
    cert_not_after: datetime | None
    last_heartbeat_at: datetime | None
    version: str | None
    role: str = "primary"

    @classmethod
    def of(cls, a: Agent) -> AgentOut:
        return cls(
            id=a.id,
            name=a.name,
            hostname=a.hostname,
            status=a.status,
            cert_not_after=a.cert_not_after,
            last_heartbeat_at=a.last_heartbeat_at,
            version=a.version,
            role=a.role,
        )


class AgentCreated(AgentOut):
    enrollment_token: str = Field(description="Shown once. Pass it to `carborewind-agent enroll`.")
    enrollment_expires_at: datetime


async def _audit(
    db: DbSession, admin: Principal, request: Request, action: str, agent: Agent
) -> None:
    await audit.record(
        db,
        action=action,
        outcome=Outcome.SUCCESS,
        actor_id=str(admin.user.id),
        actor_name=admin.user.username,
        target_type="agent",
        target_id=str(agent.id),
        source_ip=client_ip(request),
        details={"name": agent.name, "hostname": agent.hostname},
    )


@router.get("", response_model=list[AgentOut])
async def list_agents(admin: Admin, db: DbSession) -> list[AgentOut]:
    return [AgentOut.of(a) for a in await db.scalars(select(Agent).order_by(Agent.name))]


@router.post("", response_model=AgentCreated, status_code=status.HTTP_201_CREATED)
async def create_agent(
    body: AgentCreate, admin: Admin, db: DbSession, settings: AppSettings, request: Request
) -> AgentCreated:
    """Register an agent and return a one-time enrolment token.

    The name of an agent never enrolled or revoked is taken again (same id, history kept);
    an enrolled agent is refused, so that a typo cannot hand its identity to another VM
    (``POST /api/agents/{id}/token`` does that on purpose)."""
    token = secrets.token_urlsafe(32)
    expires = datetime.now(UTC) + timedelta(minutes=settings.agent_enrollment_minutes)
    agent = await db.scalar(select(Agent).where(Agent.name == body.name).with_for_update())
    if agent is not None and agent.status is AgentStatus.ACTIVE:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            "an enrolled agent already has this name: choose another one, or give it a new "
            "enrolment token",
        )
    action = "agent.create"
    if agent is None:
        agent = Agent(name=body.name, status=AgentStatus.PENDING)
        db.add(agent)
    else:
        action = "agent.token.reissue"
        agent.status = AgentStatus.PENDING
        agent.cert_fingerprint = None
    agent.hostname = body.hostname
    agent.role = body.role
    agent.enrollment_token_hash = token_digest(token)
    agent.enrollment_expires_at = expires
    try:
        await db.flush()
    except IntegrityError as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, "agent name already exists") from exc
    await _audit(db, admin, request, action, agent)
    return AgentCreated(
        **AgentOut.of(agent).model_dump(), enrollment_token=token, enrollment_expires_at=expires
    )


@router.post("/{agent_id}/revoke", response_model=AgentOut)
async def revoke_agent(
    agent_id: uuid.UUID, admin: Admin, db: DbSession, request: Request
) -> AgentOut:
    """Revoke the agent's certificate immediately (fingerprint cleared)."""
    agent = await db.get(Agent, agent_id, with_for_update=True)
    if agent is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "agent not found")
    agent.status = AgentStatus.REVOKED
    agent.cert_fingerprint = None
    agent.enrollment_token_hash = None
    await _audit(db, admin, request, "agent.revoke", agent)
    return AgentOut.of(agent)


class AgentToken(BaseModel):
    id: uuid.UUID
    name: str
    enrollment_token: str = Field(description="Shown once. Pass it to `carborewind-agent enroll`.")
    enrollment_expires_at: datetime


@router.post("/{agent_id}/token", response_model=AgentToken)
async def reissue_token(
    agent_id: uuid.UUID, admin: Admin, db: DbSession, settings: AppSettings, request: Request
) -> AgentToken:
    """New one-time enrolment token for an existing agent: a VM whose certificate was lost
    or revoked enrols again under the same name and keeps its history. The current
    certificate keeps working until the enrolment replaces it."""
    agent = await db.get(Agent, agent_id, with_for_update=True)
    if agent is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "agent not found")
    token = secrets.token_urlsafe(32)
    expires = datetime.now(UTC) + timedelta(minutes=settings.agent_enrollment_minutes)
    agent.enrollment_token_hash = token_digest(token)
    agent.enrollment_expires_at = expires
    await _audit(db, admin, request, "agent.token.reissue", agent)
    return AgentToken(
        id=agent.id, name=agent.name, enrollment_token=token, enrollment_expires_at=expires
    )


# ------------------------------------------------------------------ package updates


class UpdateAgentOut(BaseModel):
    id: uuid.UUID
    name: str
    role: str
    status: AgentStatus
    version: str | None
    requested: bool
    last: dict[str, Any] | None  # last attempt: version, ok, error, at


class UpdateOut(BaseModel):
    published: dict[str, Any] | None  # version, size of the signed package
    auto: bool
    agents: list[UpdateAgentOut]


class UpdateIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    auto: bool


async def _update_view(db: DbSession) -> UpdateOut:
    agents = list(
        await db.scalars(
            select(Agent).where(Agent.status == AgentStatus.ACTIVE).order_by(Agent.name)
        )
    )
    cfg = await agent_update.settle(db, agents)
    package = agent_update.published()
    return UpdateOut(
        published={"version": package["version"], "size": package["size"]} if package else None,
        auto=cfg.auto,
        agents=[
            UpdateAgentOut(
                id=a.id,
                name=a.name,
                role=a.role,
                status=a.status,
                version=a.version,
                requested=str(a.id) in cfg.requested,
                last=(a.storage or {}).get("upgrade"),
            )
            for a in agents
        ],
    )


@router.get("/update", response_model=UpdateOut)
async def update_overview(admin: Admin, db: DbSession) -> UpdateOut:
    """The package this server offers, and the version of each agent."""
    return await _update_view(db)


@router.put("/update", response_model=UpdateOut)
async def update_settings(
    body: UpdateIn, admin: Admin, db: DbSession, request: Request
) -> UpdateOut:
    cfg = await agent_update.load(db)
    cfg.auto = body.auto
    await agent_update.save(db, cfg)
    await audit.record(
        db,
        action="agent.update.settings",
        outcome=Outcome.SUCCESS,
        actor_id=str(admin.user.id),
        actor_name=admin.user.username,
        source_ip=client_ip(request),
        details={"auto": body.auto},
    )
    return await _update_view(db)


@router.post("/{agent_id}/upgrade", response_model=UpdateOut)
async def request_upgrade(
    agent_id: uuid.UUID, admin: Admin, db: DbSession, request: Request
) -> UpdateOut:
    """Install the published package on this agent (within ten minutes, when idle)."""
    agent = await db.get(Agent, agent_id)
    if agent is None or agent.status is not AgentStatus.ACTIVE:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "agent not found")
    if agent_update.published() is None:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            "no signed agent package on this server: run install-server.sh again",
        )
    cfg = await agent_update.load(db)
    if str(agent.id) not in cfg.requested:
        cfg.requested.append(str(agent.id))
        await agent_update.save(db, cfg)
    await _audit(db, admin, request, "agent.upgrade.request", agent)
    return await _update_view(db)
