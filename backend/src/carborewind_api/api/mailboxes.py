"""``/api/mailboxes``: everyday care of the mailboxes of a structure (menu Boîtes e-mail).

Meant for the IT staff of a regional direction: the role ``entity_admin`` is granted on one
structure and covers it and every structure below it. They see those mailboxes only and
may, nothing more:

* create a mailbox (it joins one of their structures);
* set a new password;
* change the quota;
* put a mailbox in or out of an archive policy (the policies themselves stay with the
  global administrators).

Super administrators (everything) and domain administrators (their domains) use the same
page. Every change goes through the agent's action queue, like the other account actions:
applied within a minute, the outcome listed under « Demandes ».
"""

from __future__ import annotations

import json
import re
import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from pydantic import BaseModel, ConfigDict, Field, field_validator
from sqlalchemy import ColumnElement, false, func, or_, select

from .. import audit, mail_traffic
from ..authz import Permission
from ..db.models import (
    Account,
    AccountAction,
    AccountStatus,
    ArchivedMessage,
    ArchivePolicy,
    Domain,
    OrgUnit,
    Outcome,
    User,
)
from ..notifications import SecretKeyError, encrypt
from .deps import AppSettings, DbSession, Principal, client_ip, require
from .mail import PasswordIn
from .schemas import MAX_PAGE, Page

router = APIRouter(prefix="/api/mailboxes", tags=["mailboxes"])

Manager = Annotated[Principal, Depends(require(Permission.MAILBOXES_MANAGE))]
PERM = Permission.MAILBOXES_MANAGE
LOCAL_PART = re.compile(r"^[a-z0-9](?:[a-z0-9._-]{0,62}[a-z0-9])?$")
# Profile fields of the creation form → Carbonio attributes (the agent checks them again).
PROFILE_ATTRS = {
    "first_name": "givenName",
    "last_name": "sn",
    "display_name": "displayName",
    "title": "title",
    "company": "company",
    "department": "ou",
    "employee_number": "employeeNumber",
    "phone": "telephoneNumber",
    "mobile": "mobile",
    "street": "street",
    "postal_code": "postalCode",
    "city": "l",
    "state": "st",
    "country": "co",
    "description": "description",
    "notes": "zimbraNotes",
}
LOCALES = ("fr", "en", "ar")


# ------------------------------------------------------------------ scope


@dataclass
class Scope:
    """Mailboxes a user may manage: all of them, some domains, some structures (with the
    structures below them)."""

    everything: bool
    domains: set[uuid.UUID]
    units: set[uuid.UUID]

    def condition(self) -> ColumnElement[bool] | None:
        if self.everything:
            return None
        parts: list[ColumnElement[bool]] = []
        if self.domains:
            parts.append(Account.domain_id.in_(self.domains))
        if self.units:
            parts.append(Account.org_unit_id.in_(self.units))
        return or_(*parts) if parts else false()

    def covers(self, account: Account) -> bool:
        return (
            self.everything
            or account.domain_id in self.domains
            or (account.org_unit_id is not None and account.org_unit_id in self.units)
        )


def subtree(parents: dict[uuid.UUID, uuid.UUID | None], roots: set[uuid.UUID]) -> set[uuid.UUID]:
    children: dict[uuid.UUID | None, list[uuid.UUID]] = {}
    for unit, parent in parents.items():
        children.setdefault(parent, []).append(unit)
    out: set[uuid.UUID] = set()
    todo = [r for r in roots if r in parents]
    while todo:
        unit = todo.pop()
        if unit not in out:
            out.add(unit)
            todo.extend(children.get(unit, []))
    return out


async def scope_of(db: DbSession, principal: Principal) -> Scope:
    domains = principal.access.domains(PERM)
    if domains is None:
        return Scope(True, set(), set())
    roots = principal.access.units(PERM)
    units: set[uuid.UUID] = set()
    if roots:
        parents = dict((await db.execute(select(OrgUnit.id, OrgUnit.parent_id))).tuples().all())
        units = subtree(parents, roots)
    return Scope(False, domains, units)


async def _account(db: DbSession, scope: Scope, account_id: uuid.UUID) -> Account:
    account = await db.get(Account, account_id)
    if account is None or account.status is AccountStatus.DELETED or not scope.covers(account):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "not found")
    return account


def _creating(account: Account) -> bool:
    return account.carbonio_id.startswith(mail_traffic.NEW_PREFIX)


async def _audit(
    db: DbSession,
    principal: Principal,
    request: Request,
    action: str,
    account: Account,
    **details: Any,
) -> None:
    await audit.record(
        db,
        action=action,
        outcome=Outcome.SUCCESS,
        actor_id=str(principal.user.id),
        actor_name=principal.user.username,
        source_ip=client_ip(request),
        target_type="account",
        target_id=account.email,
        domain_id=account.domain_id,
        details=details,
    )


# ------------------------------------------------------------------ options


class UnitOption(BaseModel):
    id: uuid.UUID
    code: str
    name: str
    kind: str
    parent_id: uuid.UUID | None


class DomainOption(BaseModel):
    id: uuid.UUID
    name: str


class PolicyOption(BaseModel):
    id: uuid.UUID
    name: str
    enabled: bool
    mode: str
    older_than_days: int


class OptionsOut(BaseModel):
    everything: bool
    units: list[UnitOption]
    domains: list[DomainOption]
    cos: list[str]
    policies: list[PolicyOption]
    # Most common quota of the mailboxes in scope: the form's suggestion (None: none yet).
    usual_quota_bytes: int | None
    locales: list[str]


async def _domains(db: DbSession, scope: Scope) -> list[Domain]:
    """Domains a new mailbox may use: those of the mailboxes already in scope; all of them
    for a structure that has none yet (or for a global administrator)."""
    rows = list(await db.scalars(select(Domain).order_by(Domain.name)))
    if scope.everything:
        return rows
    allowed = set(scope.domains)
    if scope.units:
        used = set(
            await db.scalars(
                select(Account.domain_id)
                .where(
                    Account.org_unit_id.in_(scope.units), Account.status != AccountStatus.DELETED
                )
                .distinct()
            )
        )
        allowed |= used or {d.id for d in rows}
    return [d for d in rows if d.id in allowed]


@router.get("/options", response_model=OptionsOut)
async def options(principal: Manager, db: DbSession) -> OptionsOut:
    """What the page and the creation form offer to this user."""
    scope = await scope_of(db, principal)
    units = list(await db.scalars(select(OrgUnit).order_by(OrgUnit.name)))
    if not scope.everything:
        units = [u for u in units if u.id in scope.units]
    live = Account.status != AccountStatus.DELETED
    in_scope = scope.condition()
    quota_query = (
        select(Account.quota_bytes)
        .where(live, Account.quota_bytes.is_not(None))
        .group_by(Account.quota_bytes)
        .order_by(func.count().desc())
        .limit(1)
    )
    if in_scope is not None:
        quota_query = quota_query.where(in_scope)
    cos = await db.scalars(
        select(Account.cos).where(live, Account.cos.is_not(None)).distinct().order_by(Account.cos)
    )
    policies = await db.scalars(select(ArchivePolicy).order_by(ArchivePolicy.name))
    return OptionsOut(
        everything=scope.everything,
        units=[
            UnitOption(id=u.id, code=u.code, name=u.name, kind=u.kind, parent_id=u.parent_id)
            for u in units
        ],
        domains=[DomainOption(id=d.id, name=d.name) for d in await _domains(db, scope)],
        cos=[c for c in cos if c],
        policies=[
            PolicyOption(
                id=p.id,
                name=p.name,
                enabled=p.enabled,
                mode=p.mode,
                older_than_days=p.older_than_days,
            )
            for p in policies
        ],
        usual_quota_bytes=await db.scalar(quota_query),
        locales=list(LOCALES),
    )


# ------------------------------------------------------------------ list


class PendingOut(BaseModel):
    action: str
    created_at: datetime


class MailboxOut(BaseModel):
    id: uuid.UUID
    email: str
    display_name: str | None
    first_name: str | None
    last_name: str | None
    title: str | None
    # Carbonio profile (title, company, department, phones, address, notes…).
    profile: dict[str, str]
    status: AccountStatus
    creating: bool  # asked from CarboRewind, not created in Carbonio yet
    org_unit_id: uuid.UUID | None
    org_unit: str | None
    cos: str | None
    quota_bytes: int | None
    used_bytes: int | None
    last_login_at: datetime | None
    password_changed_at: datetime | None
    password_expires_at: datetime | None
    password_must_change: bool
    archive_policies: list[uuid.UUID]  # policies whose scope holds this mailbox
    archived_messages: int
    archived_bytes: int
    pending: list[PendingOut]


def covered_by(policy: ArchivePolicy, account: Account) -> bool:
    """Same rule as :func:`carborewind_api.archiving.scope_query`."""
    key = str(account.id)
    return (
        account.status in (AccountStatus.ACTIVE, AccountStatus.LOCKED)
        and (not policy.domain_ids or str(account.domain_id) in policy.domain_ids)
        and (not policy.account_ids or key in policy.account_ids)
        and key not in policy.exclude_account_ids
        and (policy.include_admins or not account.is_admin)
    )


async def _out(db: DbSession, rows: Sequence[tuple[Account, str | None]]) -> list[MailboxOut]:
    ids = [a.id for a, _ in rows]
    archived = {
        account_id: (int(count), int(size or 0))
        for account_id, count, size in (
            await db.execute(
                select(
                    ArchivedMessage.account_id,
                    func.count(),
                    func.sum(ArchivedMessage.size),
                )
                .where(ArchivedMessage.account_id.in_(ids), ArchivedMessage.removed_at.is_(None))
                .group_by(ArchivedMessage.account_id)
            )
        ).tuples()
    }
    pending: dict[uuid.UUID, list[PendingOut]] = {}
    for action in await db.scalars(
        select(AccountAction)
        .where(AccountAction.account_id.in_(ids), AccountAction.status == "pending")
        .order_by(AccountAction.created_at)
    ):
        pending.setdefault(action.account_id, []).append(
            PendingOut(action=action.action, created_at=action.created_at)
        )
    policies = list(await db.scalars(select(ArchivePolicy)))
    items = []
    for account, unit_name in rows:
        count, size = archived.get(account.id, (0, 0))
        items.append(
            MailboxOut(
                id=account.id,
                email=account.email,
                display_name=account.display_name,
                first_name=account.first_name,
                last_name=account.last_name,
                title=(account.profile or {}).get("title"),
                profile={k: str(v) for k, v in (account.profile or {}).items() if v},
                status=account.status,
                creating=_creating(account),
                org_unit_id=account.org_unit_id,
                org_unit=unit_name,
                cos=account.cos,
                quota_bytes=account.quota_bytes,
                used_bytes=account.used_bytes,
                last_login_at=account.last_login_at,
                password_changed_at=account.password_changed_at,
                password_expires_at=account.password_expires_at,
                password_must_change=account.password_must_change,
                archive_policies=[p.id for p in policies if covered_by(p, account)],
                archived_messages=count,
                archived_bytes=size,
                pending=pending.get(account.id, []),
            )
        )
    return items


@router.get("", response_model=Page[MailboxOut])
async def list_mailboxes(
    principal: Manager,
    db: DbSession,
    q: Annotated[str | None, Query(max_length=255)] = None,
    unit_id: uuid.UUID | None = None,
    limit: Annotated[int, Query(ge=1, le=MAX_PAGE)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> Page[MailboxOut]:
    """Mailboxes in scope, by address; ``unit_id`` narrows to a structure and below it."""
    scope = await scope_of(db, principal)
    where: list[ColumnElement[bool]] = [Account.status != AccountStatus.DELETED]
    if (cond := scope.condition()) is not None:
        where.append(cond)
    if unit_id is not None:
        parents = dict((await db.execute(select(OrgUnit.id, OrgUnit.parent_id))).tuples().all())
        where.append(Account.org_unit_id.in_(subtree(parents, {unit_id})))
    if q and q.strip():
        like = f"%{q.strip().lower().replace('%', '').replace('_', '')}%"
        where.append(
            or_(
                Account.email.ilike(like),
                Account.display_name.ilike(like),
                Account.last_name.ilike(like),
                Account.first_name.ilike(like),
            )
        )
    total = await db.scalar(select(func.count()).select_from(Account).where(*where))
    rows = list(
        (
            await db.execute(
                select(Account, OrgUnit.name)
                .outerjoin(OrgUnit, OrgUnit.id == Account.org_unit_id)
                .where(*where)
                .order_by(Account.email)
                .limit(limit)
                .offset(offset)
            )
        ).tuples()
    )
    items = await _out(db, rows)
    return Page(items=items, total=total or 0, limit=limit, offset=offset)


# ------------------------------------------------------------------ create


class CreateIn(PasswordIn):
    model_config = ConfigDict(extra="forbid")

    local_part: str = Field(min_length=1, max_length=64)
    domain_id: uuid.UUID
    org_unit_id: uuid.UUID | None = None  # required for an entity administrator
    first_name: str = Field(min_length=1, max_length=128)
    last_name: str = Field(min_length=1, max_length=128)
    display_name: str | None = Field(default=None, max_length=256)
    title: str | None = Field(default=None, max_length=256)
    company: str | None = Field(default=None, max_length=256)
    department: str | None = Field(default=None, max_length=256)
    employee_number: str | None = Field(default=None, max_length=64)
    phone: str | None = Field(default=None, max_length=64)
    mobile: str | None = Field(default=None, max_length=64)
    street: str | None = Field(default=None, max_length=256)
    postal_code: str | None = Field(default=None, max_length=32)
    city: str | None = Field(default=None, max_length=128)
    state: str | None = Field(default=None, max_length=128)
    country: str | None = Field(default=None, max_length=128)
    description: str | None = Field(default=None, max_length=1000)
    notes: str | None = Field(default=None, max_length=1000)
    cos: str | None = Field(default=None, max_length=255)
    quota_bytes: int | None = Field(default=None, ge=0, le=2**50)  # None: the COS one
    locale: str | None = Field(default=None, pattern="^(fr|en|ar)$")
    hide_in_gal: bool = False
    archive_policy_id: uuid.UUID | None = None  # include it at once in this archive policy

    @field_validator("local_part")
    @classmethod
    def _local(cls, value: str) -> str:
        value = value.strip().lower()
        if not LOCAL_PART.match(value) or ".." in value:
            raise ValueError("letters, digits, dot, dash and underscore only")
        return value

    @field_validator(*PROFILE_ATTRS, "cos")
    @classmethod
    def _text(cls, value: str | None) -> str | None:
        return clean_text(value)


def clean_text(value: str | None) -> str | None:
    """One line squeezed (notes keep their lines); no control character; "" → None."""
    if value is None:
        return None
    value = " ".join(value.split()) if "\n" not in value else value.strip()
    if any(ord(c) < 32 and c not in "\n\t" for c in value):
        raise ValueError("no control character")
    return value or None


class CreateOut(BaseModel):
    id: uuid.UUID
    email: str
    action_id: uuid.UUID


@router.post("", response_model=CreateOut, status_code=status.HTTP_201_CREATED)
async def create_mailbox(
    body: CreateIn,
    principal: Manager,
    db: DbSession,
    settings: AppSettings,
    request: Request,
) -> CreateOut:
    """Ask the agent to create a mailbox (within a minute). The account appears at once,
    marked « en création », and belongs to the chosen structure."""
    scope = await scope_of(db, principal)
    domain = next((d for d in await _domains(db, scope) if d.id == body.domain_id), None)
    if domain is None:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "domain not allowed")
    if body.org_unit_id is not None:
        if await db.get(OrgUnit, body.org_unit_id) is None:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "unknown structure")
        if not (scope.everything or body.org_unit_id in scope.units or domain.id in scope.domains):
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "structure not allowed")
    elif not scope.everything and domain.id not in scope.domains:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "choose a structure")
    email = f"{body.local_part}@{domain.name}"
    taken = await db.scalar(
        select(Account.id).where(
            Account.status != AccountStatus.DELETED,
            or_(Account.email == email, Account.aliases.contains([email])),
        )
    )
    if taken is not None:
        raise HTTPException(status.HTTP_409_CONFLICT, "this address already exists")
    policy = None
    if body.archive_policy_id is not None:
        policy = await db.get(ArchivePolicy, body.archive_policy_id)
        if policy is None:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "unknown archive policy")
    try:
        secret = encrypt(
            settings, json.dumps({"password": body.password, "must_change": body.must_change})
        )
    except SecretKeyError as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, str(exc)) from exc
    display = body.display_name or f"{body.first_name} {body.last_name}"
    profile = {
        k: v
        for k in PROFILE_ATTRS
        if k not in ("first_name", "last_name", "display_name") and (v := getattr(body, k))
    }
    account = Account(
        domain_id=domain.id,
        email=email,
        carbonio_id=f"{mail_traffic.NEW_PREFIX}{uuid.uuid4()}",
        status=AccountStatus.ACTIVE,
        display_name=display,
        first_name=body.first_name,
        last_name=body.last_name,
        cos=body.cos,
        quota_bytes=body.quota_bytes or None,
        profile=profile,
        org_unit_id=body.org_unit_id,
        password_must_change=body.must_change,
    )
    db.add(account)
    await db.flush()
    attrs = {
        attr: value
        for field, attr in PROFILE_ATTRS.items()
        if (value := display if field == "display_name" else getattr(body, field))
    }
    if body.quota_bytes is not None:
        attrs["zimbraMailQuota"] = str(body.quota_bytes)
    if body.locale:
        attrs["zimbraPrefLocale"] = body.locale
    if body.hide_in_gal:
        attrs["zimbraHideInGal"] = "TRUE"
    action = AccountAction(
        account_id=account.id,
        action="create",
        payload={"attrs": attrs, "cos": body.cos},
        secret=secret,
        reason=(body.reason or f"by {principal.user.username}")[:500],
        created_by=principal.user.id,
    )
    db.add(action)
    if policy is not None:
        _include(policy, account)
    await db.flush()
    await _audit(
        db,
        principal,
        request,
        "mailbox.create_request",
        account,
        org_unit_id=str(body.org_unit_id) if body.org_unit_id else None,
        cos=body.cos,
        quota_bytes=body.quota_bytes,
        archive_policy=policy.name if policy else None,
        reason=body.reason,
    )
    return CreateOut(id=account.id, email=email, action_id=action.id)


# ------------------------------------------------------------------ password, quota


class ActionOut(BaseModel):
    id: uuid.UUID | None
    action: str
    queued: bool


def _not_while_creating(account: Account) -> None:
    if _creating(account):
        raise HTTPException(
            status.HTTP_409_CONFLICT, "the mailbox is being created: try again in a minute"
        )


@router.post("/{account_id}/password", response_model=ActionOut)
async def set_password(
    account_id: uuid.UUID,
    body: PasswordIn,
    principal: Manager,
    db: DbSession,
    settings: AppSettings,
    request: Request,
) -> ActionOut:
    """New password, applied by the agent within a minute and never written to a log."""
    account = await _account(db, await scope_of(db, principal), account_id)
    _not_while_creating(account)
    if account.is_admin and not principal.access.allows(Permission.SETTINGS_MANAGE):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "administrator account")
    try:
        secret = encrypt(
            settings, json.dumps({"password": body.password, "must_change": body.must_change})
        )
    except SecretKeyError as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, str(exc)) from exc
    queued = await mail_traffic.queue_action(
        db,
        account.id,
        "password",
        body.reason or f"by {principal.user.username}",
        user_id=principal.user.id,
        secret=secret,
    )
    await _audit(
        db,
        principal,
        request,
        "account.password_request",
        account,
        must_change=body.must_change,
        reason=body.reason,
    )
    return ActionOut(id=queued.id if queued else None, action="password", queued=queued is not None)


class QuotaIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    quota_bytes: int = Field(ge=0, le=2**50)  # 0: unlimited
    reason: str | None = Field(default=None, max_length=500)


@router.post("/{account_id}/quota", response_model=ActionOut)
async def set_quota(
    account_id: uuid.UUID, body: QuotaIn, principal: Manager, db: DbSession, request: Request
) -> ActionOut:
    """New mail quota, applied by the agent within a minute."""
    account = await _account(db, await scope_of(db, principal), account_id)
    _not_while_creating(account)
    queued = await mail_traffic.queue_action(
        db,
        account.id,
        "quota",
        body.reason or f"by {principal.user.username}",
        user_id=principal.user.id,
        value=body.quota_bytes,
    )
    await _audit(
        db,
        principal,
        request,
        "account.quota_request",
        account,
        quota_bytes=body.quota_bytes,
        previous_bytes=account.quota_bytes,
        reason=body.reason,
    )
    return ActionOut(id=queued.id if queued else None, action="quota", queued=queued is not None)


# ------------------------------------------------------------------ modify


class UpdateIn(BaseModel):
    """Only the fields sent change; an empty one is cleared in Carbonio."""

    model_config = ConfigDict(extra="forbid")

    first_name: str | None = Field(default=None, max_length=128)
    last_name: str | None = Field(default=None, max_length=128)
    display_name: str | None = Field(default=None, max_length=256)
    title: str | None = Field(default=None, max_length=256)
    company: str | None = Field(default=None, max_length=256)
    department: str | None = Field(default=None, max_length=256)
    employee_number: str | None = Field(default=None, max_length=64)
    phone: str | None = Field(default=None, max_length=64)
    mobile: str | None = Field(default=None, max_length=64)
    street: str | None = Field(default=None, max_length=256)
    postal_code: str | None = Field(default=None, max_length=32)
    city: str | None = Field(default=None, max_length=128)
    state: str | None = Field(default=None, max_length=128)
    country: str | None = Field(default=None, max_length=128)
    description: str | None = Field(default=None, max_length=1000)
    notes: str | None = Field(default=None, max_length=1000)
    org_unit_id: uuid.UUID | None = None  # CarboRewind only, applied at once
    cos: str | None = Field(default=None, max_length=255)  # None: the default class
    locale: str | None = Field(default=None, pattern="^(fr|en|ar)$")  # None: the server's
    hide_in_gal: bool | None = None
    reason: str | None = Field(default=None, max_length=500)

    @field_validator(*PROFILE_ATTRS, "cos")
    @classmethod
    def _text(cls, value: str | None) -> str | None:
        return clean_text(value)


def _merge(old: dict[str, Any], new: dict[str, Any]) -> dict[str, Any]:
    out = dict(old)
    for key, value in new.items():
        out[key] = _merge(out.get(key) or {}, value) if isinstance(value, dict) else value
    return out


@router.patch("/{account_id}", response_model=ActionOut)
async def update_mailbox(
    account_id: uuid.UUID, body: UpdateIn, principal: Manager, db: DbSession, request: Request
) -> ActionOut:
    """Change the name, profile, class of service or language of a mailbox (the agent
    applies it within a minute), or its structure (at once)."""
    scope = await scope_of(db, principal)
    account = await _account(db, scope, account_id)
    _not_while_creating(account)
    if account.is_admin and not principal.access.allows(Permission.SETTINGS_MANAGE):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "administrator account")
    changed = body.model_fields_set - {"reason"}
    for name in ("first_name", "last_name"):
        if name in changed and not getattr(body, name):
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, f"{name} is required")
    if "org_unit_id" in changed and body.org_unit_id != account.org_unit_id:
        unit = body.org_unit_id
        if unit is None:
            if not scope.everything and account.domain_id not in scope.domains:
                raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "choose a structure")
        elif await db.get(OrgUnit, unit) is None:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "unknown structure")
        elif not (scope.everything or unit in scope.units or account.domain_id in scope.domains):
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "structure not allowed")
        account.org_unit_id = unit
    attrs: dict[str, str] = {}
    local: dict[str, Any] = {"profile": {}}
    for field, attr in PROFILE_ATTRS.items():
        if field not in changed:
            continue
        value = getattr(body, field) or ""
        if field == "display_name" and not value:
            first = body.first_name or account.first_name or ""
            last = body.last_name or account.last_name or ""
            value = f"{first} {last}".strip()
        attrs[attr] = value
        if field in ("first_name", "last_name", "display_name"):
            local[field] = value or None
        else:
            local["profile"][field] = value
    if "locale" in changed:
        attrs["zimbraPrefLocale"] = body.locale or ""
    if "hide_in_gal" in changed and body.hide_in_gal is not None:
        attrs["zimbraHideInGal"] = "TRUE" if body.hide_in_gal else "FALSE"
    payload: dict[str, Any] = {"attrs": attrs, "local": local}
    if "cos" in changed and body.cos != account.cos:
        payload["cos"] = body.cos or ""  # "": back to the default class
        local["cos"] = body.cos
    action = None
    if attrs or "cos" in payload:
        # A change not applied yet is completed, not replaced.
        action = await db.scalar(
            select(AccountAction)
            .where(
                AccountAction.account_id == account.id,
                AccountAction.action == "modify",
                AccountAction.status == "pending",
            )
            .with_for_update()
        )
        if action is not None:
            action.payload = _merge(action.payload or {}, payload)
        else:
            action = AccountAction(
                account_id=account.id,
                action="modify",
                payload=payload,
                reason=(body.reason or f"by {principal.user.username}")[:500],
                created_by=principal.user.id,
            )
            db.add(action)
        await db.flush()
    await _audit(
        db,
        principal,
        request,
        "mailbox.modify_request",
        account,
        fields=sorted(changed),
        reason=body.reason,
    )
    return ActionOut(id=action.id if action else None, action="modify", queued=action is not None)


# ------------------------------------------------------------------ archiving


def _include(policy: ArchivePolicy, account: Account) -> None:
    if policy.domain_ids and str(account.domain_id) not in policy.domain_ids:
        raise HTTPException(
            status.HTTP_409_CONFLICT, "this archive policy does not cover the mailbox's domain"
        )
    key = str(account.id)
    policy.exclude_account_ids = [a for a in policy.exclude_account_ids if a != key]
    if policy.account_ids and key not in policy.account_ids:
        policy.account_ids = [*policy.account_ids, key]


class ArchivingIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    policy_id: uuid.UUID
    include: bool


class ArchivingOut(BaseModel):
    archive_policies: list[uuid.UUID]


@router.post("/{account_id}/archiving", response_model=ArchivingOut)
async def set_archiving(
    account_id: uuid.UUID, body: ArchivingIn, principal: Manager, db: DbSession, request: Request
) -> ArchivingOut:
    """Put the mailbox in or out of an archive policy. Leaving a policy only narrows it;
    joining one takes the policy's settings as they are (it is not simulated again)."""
    account = await _account(db, await scope_of(db, principal), account_id)
    policy = await db.scalar(
        select(ArchivePolicy).where(ArchivePolicy.id == body.policy_id).with_for_update()
    )
    if policy is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "archive policy not found")
    key = str(account.id)
    if body.include:
        _include(policy, account)
    else:
        # Kept out explicitly: also when the policy covers whole domains.
        policy.account_ids = [a for a in policy.account_ids if a != key]
        if key not in policy.exclude_account_ids:
            policy.exclude_account_ids = [*policy.exclude_account_ids, key]
    await db.flush()
    await _audit(
        db,
        principal,
        request,
        "mailbox.archiving",
        account,
        policy=policy.name,
        include=body.include,
    )
    policies = await db.scalars(select(ArchivePolicy))
    return ArchivingOut(archive_policies=[p.id for p in policies if covered_by(p, account)])


# ------------------------------------------------------------------ requests


class RequestOut(BaseModel):
    id: uuid.UUID
    action: str
    email: str
    status: str
    error: str | None
    value: int | None
    created_at: datetime
    done_at: datetime | None
    created_by: str | None


@router.get("/requests", response_model=list[RequestOut])
async def list_requests(
    principal: Manager,
    db: DbSession,
    limit: Annotated[int, Query(ge=1, le=MAX_PAGE)] = 50,
) -> list[RequestOut]:
    """Latest creations, passwords and quotas asked on the mailboxes in scope, with their
    outcome."""
    scope = await scope_of(db, principal)
    query = (
        select(AccountAction, Account.email, User.username)
        .join(Account, Account.id == AccountAction.account_id)
        .outerjoin(User, User.id == AccountAction.created_by)
        .where(AccountAction.action.in_(("create", "modify", "password", "quota")))
        .order_by(AccountAction.created_at.desc())
        .limit(limit)
    )
    if (cond := scope.condition()) is not None:
        query = query.where(cond)
    return [
        RequestOut(
            id=action.id,
            action=action.action,
            email=email,
            status=action.status,
            error=action.error,
            value=action.value,
            created_at=action.created_at,
            done_at=action.done_at,
            created_by=username,
        )
        for action, email, username in (await db.execute(query)).tuples()
    ]


# Last: "/{account_id}" would take "/options" and "/requests".
@router.get("/{account_id}", response_model=MailboxOut)
async def get_mailbox(account_id: uuid.UUID, principal: Manager, db: DbSession) -> MailboxOut:
    """One mailbox in scope (account page: archiving, requests in progress)."""
    account = await _account(db, await scope_of(db, principal), account_id)
    unit = await db.get(OrgUnit, account.org_unit_id) if account.org_unit_id else None
    return (await _out(db, [(account, unit.name if unit else None)]))[0]
