"""Mail traffic: sending limits per mailbox, spam received, spam senders.

The agent reads the Carbonio MTA log and sends, every minute, absolute counters per UTC
hour (see ``carborewind_agent.maillog``); they are upserted here, then the **sending
limits** (``app_settings`` row ``mail_limits``) are checked for the senders concerned:

* messages and recipients sent in the current hour, and over the last 24 hours;
* spam sent over the last 24 hours (spam submitted by a local account: stolen password).

A limit reached creates one alert per account, metric and window (hour, or UTC day for the
daily limits), sends the ``mail_limit`` notification and, when the action is ``lock``, queues
a lock of the account that the agent applies within a minute (``zimbraAccountStatus =
locked``: no more webmail, IMAP or SMTP authentication). Exempted addresses (newsletters,
application accounts) are never limited. Unlocking is an explicit action of an
administrator.
"""

from __future__ import annotations

import ipaddress
import json
import uuid
from dataclasses import asdict, dataclass, field

__all__ = ["asdict"]
from datetime import UTC, datetime, timedelta
from typing import Any, Literal

from sqlalchemy import func, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from . import audit, firewall
from .config import Settings
from .db.models import (
    Account,
    AccountAction,
    AccountStatus,
    ActorType,
    AppSetting,
    IpAction,
    LoginFailure,
    MailAlert,
    MailStat,
    Notification,
    Outcome,
    SpamSender,
)
from .notifications import SecretKeyError, decrypt, notify

LIMITS_KEY = "mail_limits"
METRICS = (
    "sent_messages_hour",
    "sent_recipients_hour",
    "sent_messages_day",
    "sent_recipients_day",
    "spam_sent_day",
)
KEEP_DAYS = 90


@dataclass
class MailLimits:
    enabled: bool = False
    # 0 = no limit for that metric.
    sent_messages_hour: int = 0
    sent_recipients_hour: int = 0
    sent_messages_day: int = 0
    sent_recipients_day: int = 0
    spam_sent_day: int = 0
    action: Literal["alert", "lock"] = "alert"
    exempt: list[str] = field(default_factory=list)
    # Safety: never more automatic locks than this per hour (beyond: alert only), and
    # administrator accounts are never locked automatically.
    max_auto_locks_per_hour: int = 3
    # Put the public addresses the excess came from (authenticated SMTP) on the firewall
    # list (pfBlockerNG), for this many days. Never the whitelist nor private addresses.
    block_ips: bool = False

    @classmethod
    def from_json(cls, data: dict[str, Any] | None) -> MailLimits:
        out = cls()
        for key, value in (data or {}).items():
            if hasattr(out, key):
                setattr(out, key, value)
        return out


async def load_limits(db: AsyncSession) -> MailLimits:
    row = await db.get(AppSetting, LIMITS_KEY)
    return MailLimits.from_json(row.value if row else None)


async def save_limits(db: AsyncSession, limits: MailLimits) -> None:
    value = asdict(limits)
    await db.execute(
        insert(AppSetting)
        .values(key=LIMITS_KEY, value=value, updated_at=func.now())
        .on_conflict_do_update(
            index_elements=["key"], set_={"value": value, "updated_at": func.now()}
        )
    )


def hour_start(moment: datetime) -> datetime:
    return moment.astimezone(UTC).replace(minute=0, second=0, microsecond=0)


def _ips(value: Any) -> dict[str, int]:
    """{ip: messages} from the agent, validated (at most 20 addresses)."""
    out: dict[str, int] = {}
    for ip, count in (value or {}).items() if isinstance(value, dict) else []:
        try:
            out[str(ipaddress.ip_address(str(ip)))] = int(count)
        except (ValueError, TypeError):
            continue
        if len(out) >= 20:
            break
    return out


async def record(db: AsyncSession, hours: list[dict[str, Any]]) -> set[str]:
    """Upsert the counters; returns the senders whose sending counters changed."""
    emails: set[str] = set()
    for h in hours:
        emails |= set(h.get("sent", {})) | set(h.get("spam_in", {})) | set(h.get("spam_out", {}))
        emails |= set(h.get("received", {}))
    ids = (
        {
            e: i
            for e, i in await db.execute(
                select(Account.email, Account.id).where(
                    Account.email.in_(emails), Account.status != AccountStatus.DELETED
                )
            )
        }
        if emails
        else {}
    )
    senders: set[str] = set()
    for h in hours:
        hour = hour_start(datetime.fromisoformat(h["hour"]))
        sent, spam_in, spam_out = h.get("sent", {}), h.get("spam_in", {}), h.get("spam_out", {})
        sent_ips = h.get("sent_ips", {})
        received = h.get("received", {})
        rows = [
            {
                "hour": hour,
                "email": email,
                "account_id": ids.get(email),
                "sent_messages": int((sent.get(email) or [0, 0])[0]),
                "sent_recipients": int((sent.get(email) or [0, 0])[1]),
                "sent_bytes": int([*(sent.get(email) or []), 0, 0, 0][2]),
                "received_messages": int((received.get(email) or [0, 0])[0]),
                "received_bytes": int((received.get(email) or [0, 0])[1]),
                "spam_received": int(spam_in.get(email, 0)),
                "spam_sent": int(spam_out.get(email, 0)),
                "client_ips": _ips(sent_ips.get(email)),
            }
            for email in set(sent) | set(spam_in) | set(spam_out) | set(received)
        ]
        senders |= set(sent) | set(spam_out)
        if rows:
            stmt = insert(MailStat).values(rows)
            await db.execute(
                stmt.on_conflict_do_update(
                    index_elements=["hour", "email"],
                    set_={
                        "account_id": stmt.excluded.account_id,
                        "sent_messages": stmt.excluded.sent_messages,
                        "sent_recipients": stmt.excluded.sent_recipients,
                        "sent_bytes": stmt.excluded.sent_bytes,
                        "received_messages": stmt.excluded.received_messages,
                        "received_bytes": stmt.excluded.received_bytes,
                        "spam_received": stmt.excluded.spam_received,
                        "spam_sent": stmt.excluded.spam_sent,
                        "client_ips": stmt.excluded.client_ips,
                    },
                )
            )
        spam = h.get("spam_senders", {})
        if spam:
            stmt2 = insert(SpamSender).values(
                [
                    {
                        "hour": hour,
                        "sender": sender[:320],
                        "count": int(v.get("count", 0)),
                        "ips": [str(ip)[:64] for ip in v.get("ips", [])][:10],
                        "rcpts": [str(r).lower()[:320] for r in v.get("rcpts", [])][:10],
                    }
                    for sender, v in spam.items()
                ]
            )
            await db.execute(
                stmt2.on_conflict_do_update(
                    index_elements=["hour", "sender"],
                    set_={
                        "count": stmt2.excluded.count,
                        "ips": stmt2.excluded.ips,
                        "rcpts": stmt2.excluded.rcpts,
                    },
                )
            )
    return senders


async def evaluate(db: AsyncSession, senders: set[str], now: datetime) -> list[MailAlert]:
    """Check the limits for these senders; returns the new alerts."""
    limits = await load_limits(db)
    exempt = {e.lower() for e in limits.exempt}
    candidates = sorted(s for s in senders if s not in exempt)
    if not limits.enabled or not candidates:
        return []
    current = hour_start(now)
    day_from = current - timedelta(hours=23)
    day_window = now.astimezone(UTC).replace(hour=0, minute=0, second=0, microsecond=0)
    rows = await db.execute(
        select(
            MailStat.email,
            func.sum(MailStat.sent_messages).filter(MailStat.hour == current),
            func.sum(MailStat.sent_recipients).filter(MailStat.hour == current),
            func.sum(MailStat.sent_messages),
            func.sum(MailStat.sent_recipients),
            func.sum(MailStat.spam_sent),
        )
        .where(MailStat.email.in_(candidates), MailStat.hour >= day_from)
        .group_by(MailStat.email)
    )
    accounts = {
        e: i
        for e, i in await db.execute(
            select(Account.email, Account.id).where(
                Account.email.in_(candidates), Account.status != AccountStatus.DELETED
            )
        )
    }
    alerts: list[MailAlert] = []
    for email, msg_h, rcpt_h, msg_d, rcpt_d, spam_d in rows:
        account_id = accounts.get(email)
        values = {
            "sent_messages_hour": (msg_h or 0, current),
            "sent_recipients_hour": (rcpt_h or 0, current),
            "sent_messages_day": (msg_d or 0, day_window),
            "sent_recipients_day": (rcpt_d or 0, day_window),
            "spam_sent_day": (spam_d or 0, day_window),
        }
        for metric, (value, window) in values.items():
            threshold = int(getattr(limits, metric))
            if threshold <= 0 or value < threshold:
                continue
            alert = await _raise(
                db, email, account_id, metric, int(value), threshold, window, limits.action
            )
            if alert is not None:
                alerts.append(alert)
    return alerts


async def _raise(
    db: AsyncSession,
    email: str,
    account_id: uuid.UUID | None,
    metric: str,
    value: int,
    threshold: int,
    window: datetime,
    action: str,
) -> MailAlert | None:
    inserted = await db.execute(
        insert(MailAlert)
        .values(
            email=email,
            account_id=account_id,
            metric=metric,
            value=value,
            threshold=threshold,
            window_start=window,
            action=action,
        )
        .on_conflict_do_nothing(constraint="uq_mail_alerts_window")
        .returning(MailAlert.id)
    )
    alert_id = inserted.scalar_one_or_none()
    if alert_id is None:
        return None  # already raised for this window
    alert = await db.get(MailAlert, alert_id)
    assert alert is not None  # noqa: S101
    locked = False
    if action == "lock" and account_id is not None:
        limits = await load_limits(db)
        account = await db.get(Account, account_id)
        recent = await db.scalar(
            select(func.count())
            .select_from(AccountAction)
            .where(
                AccountAction.action == "lock",
                AccountAction.alert_id.is_not(None),
                AccountAction.created_at > func.now() - timedelta(hours=1),
            )
        )
        if account is not None and account.is_admin:
            alert.action = "alert_admin"  # an administrator is never locked automatically
        elif (recent or 0) >= limits.max_auto_locks_per_hour:
            alert.action = "alert_cap"  # too many automatic locks: a human decides
        else:
            queued = await queue_action(
                db, account_id, "lock", f"{metric}: {value} >= {threshold}", alert_id=alert_id
            )
            locked = queued is not None
    limits = await load_limits(db)
    blocked = await _block_ips(db, email, window, metric, limits) if limits.block_ips else []
    alert.blocked_ips = blocked
    await notify(
        db,
        "mail_limit",
        account=email,
        metric=metric,
        value=value,
        threshold=threshold,
        action="lock" if locked else alert.action,
        ips=", ".join(blocked) or "-",
    )
    await audit.record(
        db,
        action="mail.limit_exceeded",
        outcome=Outcome.FAILURE,
        actor_type=ActorType.SYSTEM,
        actor_name="mail-traffic",
        target_type="account",
        target_id=email,
        details={
            "metric": metric,
            "value": value,
            "threshold": threshold,
            "lock": locked,
            "blocked_ips": blocked,
        },
    )
    return alert


async def _block_ips(
    db: AsyncSession, email: str, window: datetime, metric: str, limits: MailLimits
) -> list[str]:
    """Put on the firewall list the public addresses this account sent from in the window."""
    from . import firewall

    seen: dict[str, int] = {}
    for ips in await db.scalars(
        select(MailStat.client_ips).where(
            MailStat.email == email, MailStat.hour >= hour_start(window)
        )
    ):
        for ip, count in (ips or {}).items():
            seen[ip] = seen.get(ip, 0) + int(count)
    allow = await firewall.whitelist(db)
    blocked: list[str] = []
    now = datetime.now(UTC)
    for ip in sorted(seen, key=lambda i: -seen[i]):
        net = ipaddress.ip_network(ip)
        if not firewall.is_public(net) or firewall.covering(net, allow) is not None:
            continue  # the office network, a VPN, the whitelist: never blocked
        try:
            await firewall.add(
                db,
                ip,
                reason=f"Envoi massif : {email} ({metric})",
                by_id=None,
                by_name="limites d'envoi",
                now=now,
            )
        except firewall.FirewallError:
            continue
        blocked.append(ip)
    return blocked


async def queue_action(
    db: AsyncSession,
    account_id: uuid.UUID,
    action: Literal["lock", "unlock", "close", "delete", "quota", "password"],
    reason: str | None,
    *,
    alert_id: uuid.UUID | None = None,
    user_id: uuid.UUID | None = None,
    value: int | None = None,
    secret: str | None = None,
) -> AccountAction | None:
    """Queue a lock/close/unlock/delete, a quota change or a password reset for the agent (None if
    the same one is already pending). Quota, password and status changes do not replace each
    other; a new password replaces a pending one."""
    separate = ("quota", "password")
    family = (
        AccountAction.action == action
        if action in separate
        else AccountAction.action.not_in(separate)
    )
    pending = await db.scalar(
        select(AccountAction).where(
            AccountAction.account_id == account_id,
            AccountAction.status == "pending",
            family,
        )
    )
    if pending is not None:
        if pending.action == action and pending.value == value and action != "password":
            return None
        pending.status, pending.error, pending.secret = "failed", "superseded", None
    row = AccountAction(
        account_id=account_id,
        action=action,
        value=value,
        reason=(reason or "")[:500] or None,
        alert_id=alert_id,
        created_by=user_id,
        secret=secret,
    )
    db.add(row)
    await db.flush()
    return row


PASSWORD_TTL = timedelta(hours=1)
# Account rows of mailboxes asked from CarboRewind and not created yet in Carbonio carry this
# in place of the zimbraId (the inventory then finds them by address).
NEW_PREFIX = "new:"


async def forget_uncreated(db: AsyncSession, account_ids: list[uuid.UUID], now: datetime) -> None:
    """The creation failed: the placeholder account is marked deleted (its request stays)."""
    if account_ids:
        await db.execute(
            update(Account)
            .where(Account.id.in_(account_ids), Account.carbonio_id.startswith(NEW_PREFIX))
            .values(status=AccountStatus.DELETED, deleted_at=now)
        )


SIGNATURES_PER_PASS = 50  # a password not applied by then is dropped


async def pending_actions(
    db: AsyncSession, settings: Settings | None = None
) -> list[dict[str, Any]]:
    """Actions for the agent. A password reset carries the new password, decrypted for this
    answer only (mutual TLS); one waiting for more than an hour is dropped, password erased."""
    now = datetime.now(UTC)
    expired = (
        await db.execute(
            update(AccountAction)
            .where(
                AccountAction.action.in_(("password", "create")),
                AccountAction.status == "pending",
                AccountAction.created_at < now - PASSWORD_TTL,
            )
            .values(
                status="failed",
                error="expired: not applied within an hour",
                secret=None,
                done_at=now,
            )
            .returning(AccountAction.account_id, AccountAction.action)
        )
    ).all()
    # A mailbox never created leaves no account behind.
    await forget_uncreated(db, [a for a, kind in expired if kind == "create"], now)

    def waiting(signature: bool, limit: int) -> Any:
        kind = AccountAction.action == "signature"
        return (
            select(AccountAction, Account)
            .join(Account, Account.id == AccountAction.account_id)
            .where(AccountAction.status == "pending", kind if signature else ~kind)
            .order_by(AccountAction.created_at)
            .limit(limit)
        )

    # Signatures (often thousands at once) go by smaller batches and never delay a lock.
    rows = [
        *(await db.execute(waiting(False, 100))).tuples(),
        *(await db.execute(waiting(True, SIGNATURES_PER_PASS))).tuples(),
    ]
    out: list[dict[str, Any]] = []
    for a, acc in rows:
        item: dict[str, Any] = {
            "id": str(a.id),
            "action": a.action,
            "carbonio_id": acc.carbonio_id,
            "email": acc.email,
            "reason": a.reason,
        }
        if a.action == "quota":
            item["value"] = a.value
        if a.action == "signature":
            item["signature"] = {k: v for k, v in (a.payload or {}).items() if k != "batch"}
        if a.action == "create":
            item["create"] = dict(a.payload or {})
        if a.action == "modify":
            item["modify"] = {k: v for k, v in (a.payload or {}).items() if k != "local"}
        if a.action in ("password", "create"):
            try:
                if settings is None or a.secret is None:
                    raise SecretKeyError("no password to send")
                item.update(json.loads(decrypt(settings, a.secret)))
            except (SecretKeyError, ValueError) as exc:
                a.status, a.error, a.secret = "failed", str(exc)[:500], None
                a.done_at = now
                if a.action == "create":
                    await forget_uncreated(db, [a.account_id], now)
                continue
        out.append(item)
    return out


async def pending_ip_actions(db: AsyncSession) -> list[dict[str, Any]]:
    rows = await db.scalars(
        select(IpAction)
        .where(IpAction.status == "pending")
        .order_by(IpAction.created_at)
        .limit(100)
    )
    return [
        {"id": str(a.id), "action": a.action, "ip": a.ip, "restart_mailbox": a.restart_mailbox}
        for a in rows
    ]


# Blocks older than this when first reported (e.g. the first read of an old log) are not
# alerted: the alert is about what happens now.
ALERT_RECENT = timedelta(hours=2)
# One alert per address and per day: an attacker that keeps trying while blocked makes
# Carbonio log a new suspension at each attempt, which is not a new block worth a message.
ALERT_COOLDOWN = timedelta(hours=24)


async def _alerted_recently(db: AsyncSession, ip: str, now: datetime) -> bool:
    return bool(
        await db.scalar(
            select(func.count()).where(
                Notification.event == "ip_blocked",
                Notification.dedup_key.like(f"ip_blocked:{ip}:%"),
                Notification.created_at >= now - ALERT_COOLDOWN,
            )
        )
    )


async def record_logins(
    db: AsyncSession, hours: list[dict[str, Any]], now: datetime | None = None
) -> None:
    """Upsert the failed logins / suspensions per hour and IP (absolute counters), and
    alert (``ip_blocked``) on each new block by Carbonio."""
    now = now or datetime.now(UTC)
    for h in hours:
        hour = hour_start(datetime.fromisoformat(h["hour"]))
        known = {
            ip: last
            for ip, last in await db.execute(
                select(LoginFailure.ip, LoginFailure.last_suspended_at).where(
                    LoginFailure.hour == hour
                )
            )
        }
        rows: list[dict[str, Any]] = []
        for ip, c in (h.get("ips") or {}).items():
            last = c.get("last_suspended")
            last_failed = c.get("last_failed")
            rows.append(
                {
                    "hour": hour,
                    "ip": str(ip)[:64],
                    "failed_mailbox": int(c.get("failed_mailbox", 0)),
                    "failed_smtp": int(c.get("failed_smtp", 0)),
                    "suspended": int(c.get("suspended", 0)),
                    "last_suspended_at": datetime.fromisoformat(last) if last else None,
                    "last_failed_at": (
                        datetime.fromisoformat(last_failed) if last_failed else None
                    ),
                    "accounts": [str(a)[:320] for a in c.get("accounts", [])][:10],
                }
            )
        for row in rows:
            last = row["last_suspended_at"]
            before = known.get(row["ip"])
            if last and (before is None or last > before) and last >= now - ALERT_RECENT:
                # A new suspension: the address is blocked on the firewall for good.
                await firewall.block_suspended(
                    db,
                    row["ip"],
                    failed=row["failed_mailbox"] + row["failed_smtp"],
                    accounts=row["accounts"],
                    now=now,
                )
            if (
                last
                and (before is None or last > before)
                and last >= now - ALERT_RECENT
                and not await _alerted_recently(db, row["ip"], now)
            ):
                await notify(
                    db,
                    "ip_blocked",
                    dedup_key=f"ip_blocked:{row['ip']}:{last.isoformat()}",
                    ip=row["ip"],
                    at=last.strftime("%Y-%m-%d %H:%M UTC"),
                    failed=row["failed_mailbox"] + row["failed_smtp"],
                    accounts=", ".join(row["accounts"]) or "?",
                )
        for start in range(0, len(rows), 2000):
            stmt = insert(LoginFailure).values(rows[start : start + 2000])
            await db.execute(
                stmt.on_conflict_do_update(
                    index_elements=["hour", "ip"],
                    set_={
                        "failed_mailbox": stmt.excluded.failed_mailbox,
                        "failed_smtp": stmt.excluded.failed_smtp,
                        "suspended": stmt.excluded.suspended,
                        "last_suspended_at": stmt.excluded.last_suspended_at,
                        "last_failed_at": stmt.excluded.last_failed_at,
                        "accounts": stmt.excluded.accounts,
                    },
                )
            )


async def prune(db: AsyncSession, now: datetime) -> None:
    """Counters older than KEEP_DAYS are dropped (run by the scheduler)."""
    from sqlalchemy import delete

    horizon = now - timedelta(days=KEEP_DAYS)
    await db.execute(delete(MailStat).where(MailStat.hour < horizon))
    await db.execute(delete(SpamSender).where(SpamSender.hour < horizon))
    await db.execute(delete(LoginFailure).where(LoginFailure.hour < horizon))
