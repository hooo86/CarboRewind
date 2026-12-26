"""``/api/contacts/export``: a contact list ready to import into Outlook (CSV).

Two sources, combined and de-duplicated by address:

- the **accounts of one or more domains** (name, first and last name, title, company,
  department, phones, address from the Carbonio profile) — permission ``inventory:read`` on
  each domain;
- the **correspondents of one or more mailboxes**: the senders (``From``) of the messages
  in their backups, with how many messages and the date of the last one — permission
  ``content:preview`` on the domain of each mailbox (it reveals who writes to them). The
  catalogue keeps the sender of each message, not its recipients.

The file uses the column names of Outlook's own CSV export (``First Name``, ``E-mail
Address``…), comma separated, UTF-8 with a byte order mark (or Windows-1252 for older
Outlook versions). A value starting with ``=``, ``+``, ``-`` or ``@`` is prefixed with
``'`` so that a spreadsheet never runs it as a formula.
"""

from __future__ import annotations

import csv
import io
import re
import uuid
from datetime import UTC, date, datetime
from email.utils import getaddresses
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import func, select

from .. import audit
from ..authz import Permission
from ..db.models import Account, AccountStatus, Domain, ItemKind, ItemVersion, Outcome
from .deps import DbSession, Principal, client_ip, current_principal, deny

router = APIRouter(prefix="/api/contacts", tags=["contacts"])

User = Annotated[Principal, Depends(current_principal)]
MAX_ACCOUNTS = 100
MAX_CONTACTS = 50_000
MAX_SENDERS = 500_000
COLUMNS = [
    "First Name",
    "Middle Name",
    "Last Name",
    "E-mail Address",
    "E-mail Display Name",
    "E-mail 2 Address",
    "Job Title",
    "Department",
    "Company",
    "Business Phone",
    "Mobile Phone",
    "Home Phone",
    "Business Street",
    "Business City",
    "Business State",
    "Business Postal Code",
    "Business Country/Region",
    "Categories",
    "Notes",
]
# Robots: never worth a contact.
AUTOMATED = re.compile(
    r"^(no[-_.]?reply|do[-_.]?not[-_.]?reply|mailer[-_.]daemon|postmaster|bounces?|"
    r"notifications?|newsletter|news|alerts?|auto[-_.]?(reply|confirm)|daemon)"
    r"([-_.+].*)?@",
    re.IGNORECASE,
)
ADDRESS = re.compile(r"^[^@\s<>\"]{1,64}@[a-z0-9.-]{1,253}\.[a-z]{2,63}$", re.IGNORECASE)


class ExportIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    domain_ids: list[uuid.UUID] = Field(default_factory=list, max_length=200)
    include_aliases: bool = False
    account_ids: list[uuid.UUID] = Field(default_factory=list, max_length=MAX_ACCOUNTS)
    # Or the mailboxes by address (as typed in the interface).
    account_emails: list[str] = Field(default_factory=list, max_length=MAX_ACCOUNTS)
    since: date | None = None
    min_messages: int = Field(default=1, ge=1, le=10_000)
    exclude_internal: bool = True
    exclude_automated: bool = True
    category: str = Field(default="", max_length=100)
    encoding: Literal["utf-8", "windows-1252"] = "utf-8"


def _safe(value: Any) -> str:
    text = str(value or "").replace("\r", " ").replace("\n", " ").strip()
    if text[:1] in ("=", "+", "-", "@", "\t"):
        text = "'" + text
    return text


def split_name(display: str) -> tuple[str, str]:
    """(first name, last name) from a display name: « Dupont, Jean » or « Jean Dupont »."""
    name = " ".join(display.replace('"', "").split())
    if not name or "@" in name:
        return "", ""
    if "," in name:
        last, _, first = name.partition(",")
        return first.strip(), last.strip()
    parts = name.split(" ")
    if len(parts) == 1:
        return parts[0], ""
    return " ".join(parts[:-1]), parts[-1]


def parse_sender(value: str) -> tuple[str, str] | None:
    """(display name, address in lower case) of a From header, None if unusable."""
    found = getaddresses([value])
    if not found:
        return None
    display, address = found[0]
    address = address.strip().lower()
    if not ADDRESS.match(address):
        return None
    return display.strip(), address


def _row(**values: Any) -> dict[str, str]:
    return {c: _safe(values.get(c, "")) for c in COLUMNS}


@router.post("/export", response_class=Response)
async def export_contacts(
    body: ExportIn, principal: User, db: DbSession, request: Request
) -> Response:
    if not body.domain_ids and not body.account_ids and not body.account_emails:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "choose a domain or a mailbox")
    emails = {e.strip().lower() for e in body.account_emails if e.strip()}
    by_email = {
        a.email: a.id
        for a in await db.scalars(
            select(Account).where(
                func.lower(Account.email).in_(emails), Account.status != AccountStatus.DELETED
            )
        )
    }
    missing = sorted(emails - {e.lower() for e in by_email})
    if missing:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY, f"unknown mailbox: {', '.join(missing[:5])}"
        )
    account_ids = set(body.account_ids) | set(by_email.values())
    domains = list(await db.scalars(select(Domain).where(Domain.id.in_(body.domain_ids))))
    if len(domains) != len(set(body.domain_ids)) or not all(
        principal.access.allows(Permission.INVENTORY_READ, d.id) for d in domains
    ):
        raise await deny(db, principal, request, Permission.INVENTORY_READ, export="contacts")
    mailboxes = list(await db.scalars(select(Account).where(Account.id.in_(account_ids))))
    if len(mailboxes) != len(account_ids) or not all(
        principal.access.allows(Permission.CONTENT_PREVIEW, a.domain_id) for a in mailboxes
    ):
        raise await deny(db, principal, request, Permission.CONTENT_PREVIEW, export="contacts")

    rows: dict[str, dict[str, str]] = {}
    local_domains = {d.lower() for d in await db.scalars(select(Domain.name))}

    # 1. Accounts of the chosen domains.
    if domains:
        accounts = await db.scalars(
            select(Account)
            .where(
                Account.domain_id.in_([d.id for d in domains]),
                Account.status.in_([AccountStatus.ACTIVE, AccountStatus.LOCKED]),
            )
            .order_by(Account.email)
        )
        names = {d.id: d.name for d in domains}
        for a in accounts:
            p = a.profile or {}
            first, last = a.first_name or "", a.last_name or ""
            if not first and not last:
                first, last = split_name(a.display_name or "")
            aliases = [x for x in (a.aliases or []) if x] if body.include_aliases else []
            rows[a.email.lower()] = _row(
                **{
                    "First Name": first,
                    "Last Name": last,
                    "E-mail Address": a.email,
                    "E-mail Display Name": a.display_name or a.email,
                    "E-mail 2 Address": aliases[0] if aliases else "",
                    "Job Title": p.get("title"),
                    "Department": p.get("department"),
                    "Company": p.get("company"),
                    "Business Phone": p.get("phone"),
                    "Mobile Phone": p.get("mobile"),
                    "Home Phone": p.get("home_phone"),
                    "Business Street": p.get("street"),
                    "Business City": p.get("city"),
                    "Business State": p.get("state"),
                    "Business Postal Code": p.get("postal_code"),
                    "Business Country/Region": p.get("country"),
                    "Categories": body.category or names.get(a.domain_id, ""),
                }
            )

    # 2. Correspondents of the chosen mailboxes (senders of their messages).
    senders = 0
    if mailboxes:
        query = (
            select(
                ItemVersion.sender,
                func.count().label("n"),
                func.max(ItemVersion.item_date).label("last"),
            )
            .where(
                ItemVersion.account_id.in_([m.id for m in mailboxes]),
                ItemVersion.kind == ItemKind.MESSAGE,
                ItemVersion.sender.is_not(None),
            )
            .group_by(ItemVersion.sender)
            .limit(MAX_SENDERS)
        )
        if body.since:
            query = query.where(
                ItemVersion.item_date >= datetime.combine(body.since, datetime.min.time(), UTC)
            )
        own = {m.email.lower() for m in mailboxes}
        found: dict[str, dict[str, Any]] = {}
        for sender, count, last_at in (await db.execute(query)).all():
            parsed = parse_sender(str(sender))
            if parsed is None:
                continue
            display, address = parsed
            if address in own:
                continue
            if body.exclude_internal and address.rpartition("@")[2] in local_domains:
                continue
            if body.exclude_automated and AUTOMATED.match(address):
                continue
            entry = found.setdefault(address, {"display": "", "count": 0, "last": None})
            entry["count"] += int(count)
            if display and (not entry["display"] or len(display) > len(entry["display"])):
                entry["display"] = display
            if last_at and (entry["last"] is None or last_at > entry["last"]):
                entry["last"] = last_at
        for address, entry in sorted(found.items(), key=lambda kv: (-kv[1]["count"], kv[0])):
            if entry["count"] < body.min_messages or address in rows:
                continue
            given, family = split_name(entry["display"])
            seen = entry["last"].date().isoformat() if entry["last"] else "?"
            rows[address] = _row(
                **{
                    "First Name": given,
                    "Last Name": family,
                    "E-mail Address": address,
                    "E-mail Display Name": entry["display"] or address,
                    "Company": "",
                    "Categories": body.category or "Correspondants",
                    "Notes": f"{entry['count']} message(s), dernier le {seen}",
                }
            )
            senders += 1
            if len(rows) >= MAX_CONTACTS:
                break

    out = io.StringIO()
    writer = csv.DictWriter(out, fieldnames=COLUMNS, quoting=csv.QUOTE_ALL, lineterminator="\r\n")
    writer.writeheader()
    for row in list(rows.values())[:MAX_CONTACTS]:
        writer.writerow(row)
    text = out.getvalue()
    data = (
        ("﻿" + text).encode("utf-8")
        if body.encoding == "utf-8"
        else text.encode("cp1252", errors="replace")
    )
    await audit.record(
        db,
        action="contacts.export",
        outcome=Outcome.SUCCESS,
        actor_id=str(principal.user.id),
        actor_name=principal.user.username,
        source_ip=client_ip(request),
        details={
            "domains": [d.name for d in domains],
            "mailboxes": [m.email for m in mailboxes][:50],
            "contacts": len(rows),
            "correspondents": senders,
        },
    )
    stamp = datetime.now(UTC).strftime("%Y%m%d-%H%M")
    return Response(
        data,
        media_type=f"text/csv; charset={body.encoding}",
        headers={
            "Content-Disposition": f'attachment; filename="contacts-outlook-{stamp}.csv"',
            "X-Contacts-Count": str(min(len(rows), MAX_CONTACTS)),
            "Cache-Control": "no-store",
        },
    )
