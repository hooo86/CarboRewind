"""HTTPS certificate of the CarboRewind server itself: supervision and renewal requests.

Three modes, chosen by ``install-server.sh`` (``CARBOREWIND_TLS_MODE`` in .env):

- ``cloudflare``: Let's Encrypt through the Cloudflare DNS API, issued and renewed by the
  ``acme`` service (deploy/certbot/acme.py), which writes the outcome of every attempt into
  ``status.json`` (mounted at ``acme_dir``) and reads the « renew now » requests from
  ``requests/renew.json``;
- ``local_ca``: certificate signed by the local CA of the installation (825 days);
- ``custom``: certificate given with ``--tls-cert``.

Whatever the mode, the certificate checked is the one nginx actually serves: the probe
connects to the proxy (``tls_probe_host``), so a renewal that nginx has not reloaded shows.
The scheduler checks it every hour and notifies: expiry approaching, renewal failed or done.
"""

from __future__ import annotations

import asyncio
import json
import os
import socket
import ssl
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from cryptography import x509
from cryptography.x509.oid import NameOID
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from .config import Settings, get_settings
from .db.models import Agent, AgentStatus, AppSetting
from .notifications import notify
from .version_info import split_package_version

STATE_KEY = "server_certificate"
STATUS_FILE = "status.json"
REQUEST_FILE = Path("requests") / "renew.json"
MODES = ("cloudflare", "local_ca", "custom")
# Let's Encrypt renews 30 days before expiry: an alert below 21 days means renewals fail.
ALERT_DAYS = {"cloudflare": 21, "local_ca": 30, "custom": 30}
# The agents trust the system authorities (Let's Encrypt) from this release on.
AGENT_TRUST_RELEASE = (1, 1, 0)


def tls_mode(settings: Settings | None = None) -> str:
    mode = (settings or get_settings()).tls_mode
    return mode if mode in MODES else "local_ca"


def _name(cert: x509.Certificate, which: str) -> str:
    subject = cert.subject if which == "subject" else cert.issuer
    for oid in (NameOID.COMMON_NAME, NameOID.ORGANIZATION_NAME):
        values = subject.get_attributes_for_oid(oid)
        if values:
            return str(values[0].value)
    return subject.rfc4514_string()


def describe(der: bytes, now: datetime) -> dict[str, Any]:
    """What the interface shows of a DER certificate."""
    cert = x509.load_der_x509_certificate(der)
    try:
        san = cert.extensions.get_extension_for_class(x509.SubjectAlternativeName)
        names = san.value.get_values_for_type(x509.DNSName)
    except x509.ExtensionNotFound:
        names = []
    not_after = cert.not_valid_after_utc
    issuer = _name(cert, "issuer")
    organisation = cert.issuer.get_attributes_for_oid(NameOID.ORGANIZATION_NAME)
    return {
        "subject": _name(cert, "subject"),
        "issuer": issuer,
        "issuer_org": str(organisation[0].value) if organisation else None,
        "names": names,
        "not_before": cert.not_valid_before_utc.isoformat(timespec="seconds"),
        "not_after": not_after.isoformat(timespec="seconds"),
        "days_left": round((not_after - now).total_seconds() / 86400, 1),
        "serial": format(cert.serial_number, "x"),
    }


def probe(host: str, port: int, server_name: str | None, timeout: float = 10.0) -> bytes:
    """DER certificate served on ``host:port`` (no verification: this only reads it)."""
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    context.check_hostname = False
    context.verify_mode = ssl.CERT_NONE
    with (
        socket.create_connection((host, port), timeout=timeout) as raw,
        context.wrap_socket(raw, server_hostname=server_name or None) as tls,
    ):
        der = tls.getpeercert(binary_form=True)
    if not der:
        raise ssl.SSLError("no certificate presented")
    return der


def acme_status(directory: Path) -> dict[str, Any] | None:
    """The outcome of the Let's Encrypt attempts (acme service), None when absent."""
    try:
        data = json.loads((directory / STATUS_FILE).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def pending_request(directory: Path) -> dict[str, Any] | None:
    try:
        data = json.loads((directory / REQUEST_FILE).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def request_renewal(directory: Path, user: str, force: bool, now: datetime) -> dict[str, Any]:
    """Ask the acme service for an attempt now (it polls every 30 s)."""
    path = directory / REQUEST_FILE
    data = {"at": now.isoformat(timespec="seconds"), "by": user, "force": force}
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(data), encoding="utf-8")
    os.replace(tmp, path)
    return data


async def check(settings: Settings | None = None, now: datetime | None = None) -> dict[str, Any]:
    """The served certificate and the renewal state, as the interface shows them."""
    settings = settings or get_settings()
    now = now or datetime.now(UTC)
    mode = tls_mode(settings)
    out: dict[str, Any] = {
        "mode": mode,
        "checked_at": now.isoformat(timespec="seconds"),
        "certificate": None,
        "error": None,
        "alert_days": ALERT_DAYS[mode],
        "acme": None,
        "renew_pending": None,
    }
    try:
        der = await asyncio.to_thread(
            probe, settings.tls_probe_host, settings.tls_probe_port, settings.server_name
        )
        out["certificate"] = describe(der, now)
    except (OSError, ssl.SSLError, ValueError) as exc:
        out["error"] = f"{type(exc).__name__}: {exc}"[:300]
    if mode == "cloudflare":
        status = acme_status(settings.acme_dir) or {}
        last = status.get("last_attempt")
        attempt: dict[str, Any] = last if isinstance(last, dict) else {}
        out["acme"] = {
            "staging": bool(status.get("staging")),
            "last_success": status.get("last_success"),
            "next_check": status.get("next_check"),
            "last_attempt": {
                key: attempt.get(key)
                for key in ("id", "at", "reason", "ok", "renewed", "forced", "error")
            }
            if attempt
            else None,
            "output": str(attempt.get("output") or "")[-1500:] or None,
        }
        out["renew_pending"] = pending_request(settings.acme_dir)
    return out


def severity(view: dict[str, Any]) -> str:
    cert = view.get("certificate")
    if cert is None:
        return "error"
    days = float(cert["days_left"])
    attempt = (view.get("acme") or {}).get("last_attempt") or {}
    if days <= 0:
        return "error"
    if days <= view["alert_days"] or attempt.get("ok") is False:
        return "warning"
    return "ok"


async def load(db: AsyncSession) -> dict[str, Any]:
    row = await db.get(AppSetting, STATE_KEY)
    return dict(row.value) if row and isinstance(row.value, dict) else {}


async def _save(db: AsyncSession, value: dict[str, Any]) -> None:
    await db.execute(
        insert(AppSetting)
        .values(key=STATE_KEY, value=value)
        .on_conflict_do_update(index_elements=["key"], set_={"value": value})
    )


async def supervise(
    db: AsyncSession, now: datetime, settings: Settings | None = None
) -> dict[str, Any]:
    """Hourly (scheduler): check, remember, notify. Returns the view."""
    settings = settings or get_settings()
    view = await check(settings, now)
    view["severity"] = severity(view)
    previous = await load(db)
    name = settings.server_name or settings.tls_probe_host
    cert = view.get("certificate")
    if cert is not None and float(cert["days_left"]) <= view["alert_days"]:
        days = float(cert["days_left"])
        await notify(
            db,
            "server_certificate_expired" if days <= 0 else "server_certificate_expiring",
            dedup_key=f"server_certificate:{cert['serial']}:{now:%Y%m%d}",
            name=name,
            days=f"{days:.1f}",
            not_after=cert["not_after"][:16].replace("T", " "),
            mode=f"tls_{view['mode']}",
        )
    attempt = (view.get("acme") or {}).get("last_attempt") or {}
    before = ((previous.get("acme") or {}).get("last_attempt") or {}).get("id")
    if attempt.get("id") and attempt["id"] != before:
        if attempt.get("renewed"):
            await notify(
                db,
                "server_certificate_renewed",
                dedup_key=f"server_certificate_renewed:{attempt['id']}",
                name=name,
                not_after=str((cert or {}).get("not_after") or "?")[:16].replace("T", " "),
            )
        elif attempt.get("ok") is False:
            output = str((view.get("acme") or {}).get("output") or "")
            await notify(
                db,
                "server_certificate_renew_failed",
                dedup_key=f"server_certificate_renew_failed:{attempt['id']}",
                name=name,
                error=str(attempt.get("error") or "") + (f"\n\n{output}" if output else ""),
            )
    await _save(db, view)
    return view


def _release(version: str | None) -> tuple[int, ...] | None:
    release = split_package_version(version)["release"]
    try:
        return tuple(int(part) for part in str(release).split(".")[:3])
    except ValueError:
        return None


async def agents_not_ready(db: AsyncSession) -> list[tuple[str, str | None]]:
    """Active agents that would not trust a Let's Encrypt certificate yet (older than
    1.1.0: they only trusted the local CA given at enrolment)."""
    out: list[tuple[str, str | None]] = []
    for agent in await db.scalars(
        select(Agent).where(Agent.status == AgentStatus.ACTIVE).order_by(Agent.name)
    ):
        release = _release(agent.version)
        if release is None or release < AGENT_TRUST_RELEASE:
            out.append((agent.name, agent.version))
    return out
