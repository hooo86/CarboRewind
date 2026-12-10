"""Addresses to block on the network firewall (pfSense / pfBlockerNG).

CarboRewind does not touch the firewall: it publishes a plain-text list, one address or
network per line, that pfBlockerNG downloads on its own schedule (an IPv4 or IPv6 feed in
Firewall → pfBlockerNG → IP). The list holds:

- the addresses blocked by hand (menu Blocages → Pare-feu, or the « Bloquer » button next to
  an address);
- the public addresses Carbonio's invalid login filter suspended (option, on by default):
  each new suspension adds the address to the same list (``block_suspended``);
- the addresses a mailbox sent a mass mailing from (sending limits, option).

Every block is permanent: an address stays on the firewall until it is removed from the list
by hand. Removing an address suspended by Carbonio is kept, unless Carbonio suspends it again.

The whitelist is always taken out: Carbonio's trusted addresses
(``zimbraHttpThrottleSafeIPs``) and the feed's own exclusions. A blocked network that
contains a whitelisted address is split around it, so the whitelisted address stays
reachable. Automatic entries never include private, loopback or reserved addresses.

The feed URL carries a random token (only its SHA-256 is stored); requests can also be
limited to the firewall's address.
"""

from __future__ import annotations

import hashlib
import ipaddress
import secrets
from collections.abc import Iterable
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import delete, func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from .db.models import Agent, AgentStatus, AppSetting, FirewallBlock, LoginFailure

KEY = "firewall_feed"
MAX_BLOCKS = 5000
MAX_EXCLUDES = 500
# Wider than this is refused: a typo must not cut off a whole continent.
MIN_PREFIX = {4: 8, 6: 32}
KEEP_EXPIRED = timedelta(days=30)
# created_by_name of the addresses added because Carbonio suspended them.
AUTO_NAME = "Carbonio (connexions échouées)"

Network = ipaddress.IPv4Network | ipaddress.IPv6Network


class FirewallError(ValueError):
    pass


@dataclass
class FeedSettings:
    include_suspended: bool = True
    # Before blocks were permanent, the feed carried the addresses suspended in the last
    # ``suspended_days`` days; they are copied once into the list (``convert_suspended``).
    suspended_days: int = 7
    suspended_converted: bool = False
    exclude: list[str] = field(default_factory=list)
    allowed_sources: list[str] = field(default_factory=list)
    token_hash: str | None = None
    token_hint: str | None = None
    token_created_at: str | None = None
    last_fetch: dict[str, Any] | None = None

    @classmethod
    def from_json(cls, data: dict[str, Any] | None) -> FeedSettings:
        out = cls()
        for key, value in (data or {}).items():
            if hasattr(out, key):
                setattr(out, key, value)
        return out


def parse_network(value: str) -> Network:
    """A single address or a CIDR network, normalised (``10.0.0.7/24`` → ``10.0.0.0/24``)."""
    text = value.strip()
    try:
        net = ipaddress.ip_network(text, strict=False)
    except ValueError as exc:
        raise FirewallError(f"{value!r} is not an IP address or network") from exc
    if net.prefixlen < MIN_PREFIX[net.version]:
        raise FirewallError(
            f"{net} is too wide (at least /{MIN_PREFIX[net.version]} for IPv{net.version})"
        )
    return net


def label(net: Network) -> str:
    """``1.2.3.4`` for one address, ``1.2.3.0/24`` for a network."""
    return str(net.network_address) if net.num_addresses == 1 else str(net)


def networks(values: Iterable[str]) -> list[Network]:
    out: list[Network] = []
    for value in values:
        try:
            out.append(ipaddress.ip_network(str(value).strip(), strict=False))
        except ValueError:
            continue
    return out


def covering(net: Network, allow: list[Network]) -> Network | None:
    """The whitelisted network that contains all of ``net``, if any."""
    for a in allow:
        if a.version == net.version and net.subnet_of(a):  # type: ignore[arg-type]
            return a
    return None


def subtract(blocked: Iterable[Network], allow: list[Network]) -> list[Network]:
    """``blocked`` minus ``allow``, collapsed, per address family in order (v4 then v6)."""
    out: list[Network] = []
    for net in blocked:
        pieces = [net]
        for a in allow:
            if a.version != net.version:
                continue
            next_pieces: list[Network] = []
            for p in pieces:
                if p.subnet_of(a):  # type: ignore[arg-type]
                    continue
                if a.subnet_of(p):  # type: ignore[arg-type]
                    next_pieces.extend(p.address_exclude(a))  # type: ignore[arg-type]
                else:
                    next_pieces.append(p)
            pieces = next_pieces
        out.extend(pieces)
    v4 = list(ipaddress.collapse_addresses(n for n in out if n.version == 4))
    v6 = list(ipaddress.collapse_addresses(n for n in out if n.version == 6))
    return [*v4, *v6]


def is_public(net: Network) -> bool:
    return net.network_address.is_global and net.broadcast_address.is_global


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


# --------------------------------------------------------------------------- storage


async def load(db: AsyncSession) -> FeedSettings:
    row = await db.get(AppSetting, KEY)
    return FeedSettings.from_json(dict(row.value) if row else None)


async def save(db: AsyncSession, cfg: FeedSettings) -> None:
    data = asdict(cfg)
    await db.execute(
        insert(AppSetting)
        .values(key=KEY, value=data, updated_at=func.now())
        .on_conflict_do_update(
            index_elements=["key"], set_={"value": data, "updated_at": func.now()}
        )
    )


async def new_token(db: AsyncSession, now: datetime) -> str:
    """A new feed token, returned once; the previous one stops working."""
    cfg = await load(db)
    token = secrets.token_urlsafe(32)
    cfg.token_hash = hash_token(token)
    cfg.token_hint = token[-4:]
    cfg.token_created_at = now.isoformat()
    await save(db, cfg)
    return token


async def revoke_token(db: AsyncSession) -> None:
    cfg = await load(db)
    cfg.token_hash = cfg.token_hint = cfg.token_created_at = None
    await save(db, cfg)


def token_ok(cfg: FeedSettings, token: str) -> bool:
    return bool(cfg.token_hash) and secrets.compare_digest(hash_token(token), str(cfg.token_hash))


def source_ok(cfg: FeedSettings, ip: str | None) -> bool:
    allowed = networks(cfg.allowed_sources)
    if not allowed:
        return True
    if ip is None:
        return False
    try:
        addr = ipaddress.ip_address(ip)
    except ValueError:
        return False
    return any(addr.version == n.version and addr in n for n in allowed)


async def carbonio_safe_ips(db: AsyncSession) -> list[str]:
    """Carbonio's trusted addresses, as last reported by the active agents."""
    out: list[str] = []
    for storage in await db.scalars(
        select(Agent.storage).where(Agent.status == AgentStatus.ACTIVE)
    ):
        cfg = ((storage or {}).get("mail") or {}).get("login_filter")
        if isinstance(cfg, dict):
            for ip in cfg.get("safe_ips") or []:
                if ip not in out:
                    out.append(str(ip))
    return out


async def whitelist(db: AsyncSession, cfg: FeedSettings | None = None) -> list[Network]:
    cfg = cfg or await load(db)
    return networks([*(await carbonio_safe_ips(db)), *cfg.exclude])


async def active_blocks(db: AsyncSession, now: datetime) -> list[FirewallBlock]:
    return list(
        await db.scalars(
            select(FirewallBlock)
            .where((FirewallBlock.expires_at.is_(None)) | (FirewallBlock.expires_at > now))
            .order_by(FirewallBlock.created_at.desc())
        )
    )


async def suspended_ips(db: AsyncSession, cfg: FeedSettings, now: datetime) -> list[Network]:
    if not cfg.include_suspended:
        return []
    since = now - timedelta(days=max(1, int(cfg.suspended_days)))
    rows = await db.scalars(
        select(LoginFailure.ip)
        .where(LoginFailure.hour >= since, LoginFailure.suspended > 0)
        .group_by(LoginFailure.ip)
    )
    return [n for n in networks(rows) if is_public(n)]


@dataclass
class Feed:
    entries: list[Network]
    manual: int
    automatic: int
    excluded: int


async def convert_suspended(db: AsyncSession, now: datetime) -> int:
    """Once: the addresses the feed carried as « suspended in the last days » become
    permanent blocks, so that they do not leave the firewall when that window passes."""
    cfg = await load(db)
    if cfg.suspended_converted:
        return 0
    added = 0
    for net in await suspended_ips(db, cfg, now):
        if await block_suspended(db, label(net), failed=None, accounts=[], now=now):
            added += 1
    cfg = await load(db)
    cfg.suspended_converted = True
    await save(db, cfg)
    return added


async def build(db: AsyncSession, now: datetime) -> Feed:
    await convert_suspended(db, now)
    cfg = await load(db)
    allow = await whitelist(db, cfg)
    blocks = await active_blocks(db, now)
    wanted = networks(b.network for b in blocks)
    auto = sum(1 for b in blocks if b.created_by_name == AUTO_NAME)
    entries = subtract(wanted, allow)
    excluded = sum(1 for n in wanted if covering(n, allow) is not None)
    return Feed(entries=entries, manual=len(blocks) - auto, automatic=auto, excluded=excluded)


def render(feed: Feed, version: int | None, now: datetime) -> str:
    lines = [
        "# CarboRewind - addresses to block (pfBlockerNG)",
        f"# generated {now.replace(microsecond=0).isoformat()}",
    ]
    lines += [label(n) for n in feed.entries if version is None or n.version == version]
    return "\n".join(lines) + "\n"


async def record_fetch(
    db: AsyncSession, ip: str | None, version: int | None, count: int, now: datetime
) -> None:
    cfg = await load(db)
    cfg.last_fetch = {
        "at": now.isoformat(),
        "ip": ip,
        "family": f"ipv{version}" if version else "all",
        "count": count,
    }
    await save(db, cfg)


# --------------------------------------------------------------------------- blocks


async def add(
    db: AsyncSession,
    value: str,
    *,
    reason: str | None,
    by_id: Any,
    by_name: str | None,
    now: datetime,
) -> FirewallBlock:
    net = parse_network(value)
    allowed = covering(net, await whitelist(db))
    if allowed is not None:
        raise FirewallError(
            f"{label(net)} is in the whitelist ({label(allowed)}): remove it there first"
        )
    key = label(net)
    row = await db.scalar(select(FirewallBlock).where(FirewallBlock.network == key))
    if row is None:
        count = await db.scalar(select(func.count()).select_from(FirewallBlock)) or 0
        if count >= MAX_BLOCKS:
            raise FirewallError("the list is full")
        row = FirewallBlock(network=key, created_by=by_id)
        db.add(row)
    row.reason = (reason or "").strip()[:300] or None
    row.expires_at = None  # permanent: until removed by hand
    row.created_by = by_id
    row.created_by_name = by_name
    row.created_at = now
    await db.flush()
    return row


async def block_suspended(
    db: AsyncSession,
    ip: str,
    *,
    failed: int | None,
    accounts: list[str],
    now: datetime,
) -> bool:
    """Carbonio suspended ``ip``: block it on the firewall for good (option
    ``include_suspended``). Private and whitelisted addresses are never added; an address
    already in the list keeps its entry. True when added."""
    cfg = await load(db)
    if not cfg.include_suspended:
        return False
    try:
        net = ipaddress.ip_network(ip.strip(), strict=False)
    except ValueError:
        return False
    if not is_public(net) or covering(net, await whitelist(db, cfg)) is not None:
        return False
    key = label(net)
    if await db.scalar(select(FirewallBlock.id).where(FirewallBlock.network == key)):
        return False
    if (await db.scalar(select(func.count()).select_from(FirewallBlock)) or 0) >= MAX_BLOCKS:
        return False
    detail = f"{failed} échec(s)" if failed is not None else "suspendue"
    if accounts:
        detail += " ; comptes : " + ", ".join(accounts[:5])
    db.add(
        FirewallBlock(
            network=key,
            reason=f"Bloquée par Carbonio ({detail})"[:300],
            created_by=None,
            created_by_name=AUTO_NAME,
            created_at=now,
            expires_at=None,
        )
    )
    await db.flush()
    return True


async def remove(db: AsyncSession, value: str) -> str:
    key = label(parse_network(value))
    result = await db.execute(delete(FirewallBlock).where(FirewallBlock.network == key))
    if not result.rowcount:  # type: ignore[attr-defined]
        raise FirewallError("not in the list")
    return key


async def blocked_set(db: AsyncSession, now: datetime) -> list[Network]:
    return networks(b.network for b in await active_blocks(db, now))


def contains(nets: list[Network], ip: str) -> bool:
    try:
        addr = ipaddress.ip_address(ip)
    except ValueError:
        return False
    return any(addr.version == n.version and addr in n for n in nets)


async def prune(db: AsyncSession, now: datetime) -> int:
    result = await db.execute(
        delete(FirewallBlock).where(FirewallBlock.expires_at < now - KEEP_EXPIRED)
    )
    return int(result.rowcount or 0)  # type: ignore[attr-defined]


def utcnow() -> datetime:
    return datetime.now(UTC)
