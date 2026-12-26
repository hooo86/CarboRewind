"""Agent package updates offered from the interface.

``install-server.sh`` builds the agent package into ``deploy/agent-dist`` and signs it with
the server's Ed25519 key (``agent-update.json``: file, version, SHA-256, size, signature).
An agent is offered that package when its version differs and the update is wanted:
automatic for every agent, or asked for this one (Serveur de secours page). The agent
downloads it over mTLS; root on the Carbonio server installs it only if the signature
verifies with the public key built into the installed package.
"""

from __future__ import annotations

import json
import re
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from sqlalchemy import func
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from .db.models import Agent, AppSetting
from .rebuild import AGENT_DEB_DIR

SETTINGS_KEY = "agent_update"
MANIFEST = "agent-update.json"
VERSION = re.compile(r"[0-9][0-9A-Za-z.+~:-]{0,63}")
SHA256 = re.compile(r"[0-9a-f]{64}")
FILE = re.compile(r"carborewind-agent_[0-9A-Za-z.+~:-]{1,64}_amd64\.deb")


@dataclass
class UpdateSettings:
    # Every agent installs the published package by itself (default: yes; it can be turned
    # off on the Serveur de secours page).
    auto: bool = True
    requested: list[str] = field(default_factory=list)  # agent ids asked from the page

    @classmethod
    def from_json(cls, data: dict[str, Any] | None) -> UpdateSettings:
        data = data or {}
        return cls(
            auto=bool(data.get("auto", True)),
            requested=[str(i) for i in data.get("requested") or []][:100],
        )


async def load(db: AsyncSession) -> UpdateSettings:
    row = await db.get(AppSetting, SETTINGS_KEY)
    return UpdateSettings.from_json(row.value if row else None)


async def save(db: AsyncSession, cfg: UpdateSettings) -> None:
    value = asdict(cfg)
    await db.execute(
        insert(AppSetting)
        .values(key=SETTINGS_KEY, value=value, updated_at=func.now())
        .on_conflict_do_update(
            index_elements=["key"], set_={"value": value, "updated_at": func.now()}
        )
    )


def published(directory: Path | None = None) -> dict[str, Any] | None:
    """The signed package of this server, or None (not built, or manifest inconsistent)."""
    directory = directory or AGENT_DEB_DIR
    try:
        data = json.loads((directory / MANIFEST).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(data, dict):
        return None
    name, version, sha = data.get("file"), data.get("version"), data.get("sha256")
    signature, size = data.get("signature"), data.get("size")
    if not (
        isinstance(name, str)
        and FILE.fullmatch(name)
        and isinstance(version, str)
        and VERSION.fullmatch(version)
        and isinstance(sha, str)
        and SHA256.fullmatch(sha)
        and isinstance(signature, str)
        and 1 <= len(signature) <= 200
        and isinstance(size, int)
    ):
        return None
    path = directory / name
    try:
        if not path.is_file() or path.stat().st_size != size:
            return None
    except OSError:
        return None
    return {
        "file": name,
        "path": path,
        "version": version,
        "sha256": sha,
        "size": size,
        "signature": signature,
    }


async def offer(db: AsyncSession, agent: Agent, version: str | None) -> dict[str, Any] | None:
    """Note the agent's version; the package it should install now, if any."""
    if version and VERSION.fullmatch(version) and agent.version != version:
        agent.version = version
    package = published()
    if package is None or agent.version == package["version"]:
        return None
    cfg = await load(db)
    if not cfg.auto and str(agent.id) not in cfg.requested:
        return None
    return {k: package[k] for k in ("version", "sha256", "size", "signature")}


async def record(db: AsyncSession, agent: Agent, version: str, ok: bool, error: str | None) -> None:
    """Outcome of an attempt, shown on the page; a request is done once installed."""
    agent.storage = {
        **(agent.storage or {}),
        "upgrade": {
            "version": version,
            "ok": ok,
            "error": (error or None) and str(error)[:500],
            "at": datetime.now(UTC).isoformat(),
        },
    }


async def settle(db: AsyncSession, agents: list[Agent]) -> UpdateSettings:
    """Drop the requests of agents already on the published version."""
    cfg = await load(db)
    package = published()
    if package is None or not cfg.requested:
        return cfg
    done = {str(a.id) for a in agents if a.version == package["version"]}
    if done & set(cfg.requested):
        cfg.requested = [i for i in cfg.requested if i not in done]
        await save(db, cfg)
    return cfg
