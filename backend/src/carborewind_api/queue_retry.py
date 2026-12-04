"""Automatic retry of deferred mail once the destination is reachable again.

When a destination domain is down (its MX does not answer, its name does not resolve),
Postfix keeps the messages in the **deferred** queue and tries again later, waiting longer
each time (up to about an hour). This module shortens that wait:

1. with each services report (every minute) the agent lists the deferred messages, with
   their recipients and the reason Postfix gave;
2. the messages deferred because the destination could not be reached are grouped by
   recipient domain (and Carbonio server); for each group the server asks the agent, in its
   answer, to probe the destination — the address Postfix could not reach when the reason
   names it (``connect to mx.example.com[203.0.113.5]:25``), else the domain's MX — at most
   once every ``queue_auto_retry_minutes``;
3. the agent reports the probes with its next report; when the destination answers again
   (SMTP greeting ``220``), the server asks the agent to **requeue** that domain's messages
   (``mail_queue.request``: the same action as the button of Supervision → File d'attente),
   audits it and keeps it in the history shown under the queue.

Messages deferred for any other reason (mailbox full, greylisting, refused by the remote
server, ...) are left to Postfix: retrying them sooner would not help.

The state lives in ``agent.storage["queue"]["auto_retry"]``: when each destination was last
probed (``probed``), the probes asked and not answered yet, and the recent retries
(``history``, the last :data:`KEEP_HISTORY`).
"""

from __future__ import annotations

import ipaddress
import re
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from . import audit, mail_queue
from .db.models import ActorType, Agent, Outcome
from .notifications import notify

ACTOR = "auto-retry"
MAX_PROBES = 20  # destinations probed per report
KEEP_HISTORY = 20
DOMAIN = re.compile(r"(?=.{1,253}$)(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z0-9-]{2,63}")
# "connect to mx.example.com[203.0.113.5]:25: ..." / "lost connection with mx[...]"
TARGET = re.compile(
    r"(?:connect to|with) ([A-Za-z0-9.-]{1,253})\[([0-9A-Fa-f:.]{2,45})\](?::(\d{1,5}))?"
)
# Reasons meaning "the destination could not be reached" (Postfix smtp client wording).
UNREACHABLE = re.compile(
    r"connection timed out|connection refused|network is unreachable|no route to host"
    r"|host or domain name not found|name service error|temporary failure in name resolution"
    r"|lost connection with .* while receiving the initial server greeting"
    r"|timed out while receiving the initial server greeting"
    r"|delivery temporarily suspended|connect to .*:\d+:",
    re.IGNORECASE,
)


def unreachable(reason: str) -> bool:
    """Was the message deferred because its destination could not be reached?"""
    return bool(UNREACHABLE.search(reason or ""))


def target(reason: str) -> dict[str, Any]:
    """The host, address and port Postfix could not reach, when the reason names them."""
    match = TARGET.search(reason or "")
    if not match:
        return {}
    host, ip, port = match.group(1).lower().rstrip("."), match.group(2), match.group(3)
    try:
        ip = str(ipaddress.ip_address(ip))
    except ValueError:
        return {}
    number = int(port) if port else 25
    if not 1 <= number <= 65535:
        return {}
    return {"host": host if DOMAIN.fullmatch(host) else None, "ip": ip, "port": number}


def domains(recipients: str) -> list[str]:
    """Recipient domains of a queue entry (``to`` lists the addresses, comma separated)."""
    out: list[str] = []
    for address in re.split(r"[,;\s]+", recipients or ""):
        domain = address.strip("<>").rpartition("@")[2].lower().rstrip(".")
        if "@" in address and DOMAIN.fullmatch(domain) and domain not in out:
            out.append(domain)
    return out


def groups(queue_items: list[dict[str, Any]] | None) -> dict[str, dict[str, Any]]:
    """Deferred messages whose destination is unreachable, by ``server|domain``."""
    out: dict[str, dict[str, Any]] = {}
    for detail in queue_items or []:
        if detail.get("queue") != "deferred":
            continue
        server = str(detail.get("server") or "")
        for item in detail.get("items") or []:
            reason = str(item.get("reason") or "")
            if not item.get("id") or not unreachable(reason):
                continue
            for domain in domains(str(item.get("to") or "")):
                key = f"{server}|{domain}"
                group = out.setdefault(
                    key,
                    {"server": server, "domain": domain, "ids": [], "target": {}, "reason": ""},
                )
                if item["id"] not in group["ids"]:
                    group["ids"].append(str(item["id"]))
                if not group["target"]:
                    group["target"] = target(reason)
                    group["reason"] = reason[:300]
    return out


def _state(agent: Agent) -> dict[str, Any]:
    state = dict(((agent.storage or {}).get("queue") or {}).get("auto_retry") or {})
    state.setdefault("probed", {})
    state.setdefault("history", [])
    return state


def _save(agent: Agent, state: dict[str, Any]) -> None:
    queue = dict((agent.storage or {}).get("queue") or {})
    agent.storage = {**(agent.storage or {}), "queue": {**queue, "auto_retry": state}}


async def handle(
    db: AsyncSession,
    agent: Agent,
    report: dict[str, Any],
    now: datetime,
    *,
    enabled: bool,
    every_minutes: int,
) -> list[dict[str, Any]]:
    """Act on the probes the agent reports, then pick the destinations to probe now.

    Returns the probes for the agent (the ``domain_probes`` of the answer)."""
    state = _state(agent)
    if not enabled:
        if state["probed"]:
            state["probed"] = {}
            _save(agent, state)
        return []
    waiting = groups(report.get("queue_items"))
    changed = False
    for probe in report.get("domain_probes") or []:
        group = waiting.get(str(probe.get("key")))
        if group is None:
            continue  # nothing left to retry for this destination (Postfix delivered it)
        if not probe.get("ok"):
            continue
        ids = group["ids"][: mail_queue.MAX_IDS]
        mail_queue.request(agent, "requeue", "deferred", ids, group["server"] or None, ACTOR, now)
        entry = {
            "at": now.isoformat(),
            "domain": group["domain"],
            "server": group["server"],
            "count": len(ids),
            "detail": str(probe.get("detail") or "")[:200],
        }
        state["history"] = [entry, *state["history"]][:KEEP_HISTORY]
        changed = True
        await audit.record(
            db,
            action="mail_queue.auto_retry",
            outcome=Outcome.SUCCESS,
            actor_type=ActorType.SYSTEM,
            actor_name=ACTOR,
            target_type="mail_queue",
            target_id=group["domain"],
            details={"agent": agent.name, "ids": ids, "probe": entry["detail"]},
        )
        await notify(
            db,
            "queue_retry",
            dedup_key=f"queue_retry:{agent.id}:{group['domain']}:{now:%Y-%m-%d}",
            agent=agent.name,
            domain=group["domain"],
            count=len(ids),
        )
    # Forget destinations with nothing waiting; probe the others when their turn comes.
    probed = {k: v for k, v in state["probed"].items() if k in waiting}
    due = timedelta(minutes=max(1, every_minutes))
    asked: list[dict[str, Any]] = []
    for key, group in sorted(waiting.items()):
        last = probed.get(key)
        if last and now - datetime.fromisoformat(last) < due:
            continue
        if len(asked) >= MAX_PROBES:
            break
        asked.append({"key": key, "domain": group["domain"], **group["target"]})
        probed[key] = now.isoformat()
    if probed != state["probed"]:
        state["probed"] = probed
        changed = True
    if changed:
        _save(agent, state)
    return asked


def view(agent: Agent) -> dict[str, Any]:
    """What Supervision → File d'attente shows: destinations waiting, recent retries."""
    state = _state(agent)
    waiting = groups((agent.services or {}).get("queue_items"))
    return {
        "waiting": [
            {
                "domain": g["domain"],
                "server": g["server"],
                "count": len(g["ids"]),
                "reason": g["reason"],
                "probed_at": state["probed"].get(key),
            }
            for key, g in sorted(waiting.items())
        ],
        "history": state["history"],
    }
