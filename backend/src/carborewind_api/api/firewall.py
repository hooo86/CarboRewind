"""``/api/firewall``: addresses blocked on the network firewall, and the pfBlockerNG feed.

See :mod:`carborewind_api.firewall`. The feed itself (``/api/feeds/firewall/...``) needs no
session: pfBlockerNG authenticates with the token in the URL.
"""

from __future__ import annotations

import ipaddress
import uuid
from datetime import datetime
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from pydantic import BaseModel, ConfigDict, Field, field_validator
from sqlalchemy import select

from .. import audit, firewall
from ..authz import Permission
from ..db.models import FirewallBlock, Outcome
from .deps import DbSession, Principal, client_ip, require

router = APIRouter(prefix="/api/firewall", tags=["firewall"])
feed_router = APIRouter(prefix="/api/feeds/firewall", tags=["firewall"])

Admin = Annotated[Principal, Depends(require(Permission.SETTINGS_MANAGE))]


class BlockOut(BaseModel):
    id: uuid.UUID
    network: str
    reason: str | None
    created_by: str | None
    created_at: datetime
    expires_at: datetime | None
    expired: bool
    # Whitelisted since it was blocked: not in the feed.
    whitelisted: bool


class FeedSettingsOut(BaseModel):
    include_suspended: bool
    suspended_days: int
    exclude: list[str]
    allowed_sources: list[str]
    token_set: bool
    token_hint: str | None
    token_created_at: datetime | None
    last_fetch: dict[str, object] | None


class FirewallOut(BaseModel):
    blocks: list[BlockOut]
    settings: FeedSettingsOut
    whitelist: list[str]
    counts: dict[str, int]
    # Paths of the feed below the server's URL, with {token} to replace.
    paths: dict[str, str]


def _settings_out(cfg: firewall.FeedSettings) -> FeedSettingsOut:
    return FeedSettingsOut(
        include_suspended=cfg.include_suspended,
        suspended_days=cfg.suspended_days,
        exclude=cfg.exclude,
        allowed_sources=cfg.allowed_sources,
        token_set=bool(cfg.token_hash),
        token_hint=cfg.token_hint,
        token_created_at=(
            datetime.fromisoformat(cfg.token_created_at) if cfg.token_created_at else None
        ),
        last_fetch=cfg.last_fetch,
    )


async def _audit(
    db: DbSession,
    principal: Principal,
    request: Request,
    action: str,
    target: str,
    **details: object,
) -> None:
    await audit.record(
        db,
        action=action,
        outcome=Outcome.SUCCESS,
        actor_id=str(principal.user.id),
        actor_name=principal.user.username,
        target_type="ip",
        target_id=target,
        source_ip=client_ip(request),
        details=details or None,
    )


@router.get("", response_model=FirewallOut)
async def get_firewall(principal: Admin, db: DbSession) -> FirewallOut:
    now = firewall.utcnow()
    cfg = await firewall.load(db)
    allow = await firewall.whitelist(db, cfg)
    rows = list(await db.scalars(select(FirewallBlock).order_by(FirewallBlock.created_at.desc())))
    feed = await firewall.build(db, now)
    return FirewallOut(
        blocks=[
            BlockOut(
                id=b.id,
                network=b.network,
                reason=b.reason,
                created_by=b.created_by_name,
                created_at=b.created_at,
                expires_at=b.expires_at,
                expired=b.expires_at is not None and b.expires_at <= now,
                whitelisted=any(
                    firewall.covering(n, allow) is not None for n in firewall.networks([b.network])
                ),
            )
            for b in rows
        ],
        settings=_settings_out(cfg),
        whitelist=[firewall.label(n) for n in allow],
        counts={
            "manual": feed.manual,
            "automatic": feed.automatic,
            "excluded": feed.excluded,
            "ipv4": sum(1 for n in feed.entries if n.version == 4),
            "ipv6": sum(1 for n in feed.entries if n.version == 6),
        },
        paths={
            "ipv4": "/api/feeds/firewall/{token}/ipv4.txt",
            "ipv6": "/api/feeds/firewall/{token}/ipv6.txt",
        },
    )


class BlockIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    ip: str = Field(min_length=2, max_length=64)
    reason: str | None = Field(default=None, max_length=300)
    # None: until removed by hand.
    days: int | None = Field(default=None, ge=1, le=3650)


@router.post("/blocks", response_model=BlockOut, status_code=status.HTTP_201_CREATED)
async def block(body: BlockIn, principal: Admin, db: DbSession, request: Request) -> BlockOut:
    """Block an address or a network on the firewall (published in the feed)."""
    now = firewall.utcnow()
    try:
        row = await firewall.add(
            db,
            body.ip,
            reason=body.reason,
            days=body.days,
            by_id=principal.user.id,
            by_name=principal.user.username,
            now=now,
        )
    except firewall.FirewallError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, str(exc)) from exc
    await _audit(db, principal, request, "firewall.block", row.network, days=body.days)
    return BlockOut(
        id=row.id,
        network=row.network,
        reason=row.reason,
        created_by=row.created_by_name,
        created_at=row.created_at,
        expires_at=row.expires_at,
        expired=False,
        whitelisted=False,
    )


class UnblockIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    ip: str = Field(min_length=2, max_length=64)


@router.post("/blocks/remove", status_code=status.HTTP_204_NO_CONTENT)
async def unblock(body: UnblockIn, principal: Admin, db: DbSession, request: Request) -> None:
    try:
        key = await firewall.remove(db, body.ip)
    except firewall.FirewallError as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, str(exc)) from exc
    await _audit(db, principal, request, "firewall.unblock", key)


class FeedSettingsIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    include_suspended: bool = True
    suspended_days: int = Field(default=7, ge=1, le=90)
    exclude: list[str] = Field(default_factory=list, max_length=firewall.MAX_EXCLUDES)
    allowed_sources: list[str] = Field(default_factory=list, max_length=50)

    @field_validator("exclude", "allowed_sources")
    @classmethod
    def _nets(cls, values: list[str]) -> list[str]:
        out: list[str] = []
        for value in values:
            if not value.strip():
                continue
            try:
                net = firewall.label(ipaddress.ip_network(value.strip(), strict=False))
            except ValueError as exc:
                raise ValueError(f"{value!r} is not an IP address or network") from exc
            if net not in out:
                out.append(net)
        return out


@router.put("/settings", response_model=FeedSettingsOut)
async def update_settings(
    body: FeedSettingsIn, principal: Admin, db: DbSession, request: Request
) -> FeedSettingsOut:
    cfg = await firewall.load(db)
    cfg.include_suspended = body.include_suspended
    cfg.suspended_days = body.suspended_days
    cfg.exclude = body.exclude
    cfg.allowed_sources = body.allowed_sources
    await firewall.save(db, cfg)
    await _audit(db, principal, request, "firewall.settings", "feed")
    return _settings_out(cfg)


class TokenOut(BaseModel):
    # Shown once: only its SHA-256 is kept.
    token: str


@router.post("/token", response_model=TokenOut)
async def create_token(principal: Admin, db: DbSession, request: Request) -> TokenOut:
    """A new feed token (the previous URL stops working)."""
    token = await firewall.new_token(db, firewall.utcnow())
    await _audit(db, principal, request, "firewall.token", "feed")
    return TokenOut(token=token)


@router.delete("/token", status_code=status.HTTP_204_NO_CONTENT)
async def delete_token(principal: Admin, db: DbSession, request: Request) -> None:
    await firewall.revoke_token(db)
    await _audit(db, principal, request, "firewall.token_revoke", "feed")


@feed_router.get("/{token}/{name}", response_class=Response)
async def feed(
    token: str, name: Literal["ipv4.txt", "ipv6.txt", "all.txt"], db: DbSession, request: Request
) -> Response:
    """The addresses to block, one per line (pfBlockerNG IP feed)."""
    cfg = await firewall.load(db)
    ip = client_ip(request)
    if len(token) > 128 or not firewall.token_ok(cfg, token) or not firewall.source_ok(cfg, ip):
        # Same answer whatever failed: the URL does not exist for this caller.
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Not Found")
    now = firewall.utcnow()
    version = {"ipv4.txt": 4, "ipv6.txt": 6}.get(name)
    built = await firewall.build(db, now)
    body = firewall.render(built, version, now)
    count = sum(1 for n in built.entries if version is None or n.version == version)
    await firewall.record_fetch(db, ip, version, count, now)
    return Response(
        body,
        media_type="text/plain; charset=utf-8",
        headers={"Cache-Control": "no-store"},
    )
