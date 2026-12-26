"""``GET /api/accounts``: every account in the caller's scope, with Carbonio details and
backup figures, filterable on any field (Odoo-like), sortable and paged.

Filters are repeated ``f=<field>:<operator>:<value>`` parameters, all combined with AND:

=========  =========================================================================
type       operators
=========  =========================================================================
text       ``contains``, ``not_contains``, ``eq``, ``ne``, ``set``, ``not_set``
number     ``eq``, ``ne``, ``gt``, ``ge``, ``lt``, ``le``, ``set``, ``not_set``
date       ``before``, ``after`` (ISO date), ``older_days``, ``within_days`` (N), ``set``,
           ``not_set``
choice     ``in``, ``not_in`` (comma-separated values)
boolean    ``is`` (``true`` / ``false``)
=========  =========================================================================

Only whitelisted fields can be filtered or sorted on; values are bound parameters.
"""

from __future__ import annotations

import csv
import enum
import io
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response, status
from pydantic import BaseModel
from pydantic import Field as PydanticField
from sqlalchemy import (
    Boolean,
    ColumnElement,
    Float,
    Text,
    and_,
    case,
    cast,
    exists,
    false,
    func,
    literal,
    or_,
    select,
    true,
)
from sqlalchemy.orm import aliased

from .. import audit
from ..authz import Permission
from ..db.models import (
    UNUSABLE,
    Account,
    AccountList,
    AccountListMember,
    AccountStatus,
    BackupType,
    Domain,
    OrgUnit,
    Outcome,
    Policy,
    PolicyAccount,
    Snapshot,
    SnapshotStatus,
    TargetType,
)
from .accounts import latest_snapshots
from .agent import PROFILE_FIELDS
from .deps import DbSession, Principal, client_ip, require
from .schemas import MAX_PAGE, Page

router = APIRouter(tags=["accounts"])

Reader = Annotated[Principal, Depends(require(Permission.INVENTORY_READ))]

FieldType = Literal["text", "number", "date", "choice", "boolean"]


@dataclass(frozen=True)
class Field:
    type: FieldType
    expr: Callable[[Any], Any]  # column expression; receives the snapshot entity


def _covering_policies(policy_ids: list[uuid.UUID] | None = None) -> Any:
    """Enabled policies whose scope includes ``Account`` (correlated); with ``policy_ids``,
    these policies, enabled or not."""
    return (
        select(Policy.name)
        .select_from(Policy)
        .correlate(Account)
        .where(
            Policy.enabled.is_(True) if policy_ids is None else Policy.id.in_(policy_ids),
            or_(
                Policy.target_type == TargetType.GLOBAL,
                and_(
                    Policy.target_type == TargetType.DOMAIN, Policy.target_id == Account.domain_id
                ),
                and_(Policy.target_type == TargetType.ACCOUNT, Policy.target_id == Account.id),
                and_(
                    Policy.target_type == TargetType.ACCOUNTS,
                    exists()
                    .where(
                        PolicyAccount.policy_id == Policy.id, PolicyAccount.account_id == Account.id
                    )
                    .correlate(Policy, Account),
                ),
                and_(
                    Policy.target_type == TargetType.LIST,
                    exists()
                    .where(
                        AccountListMember.list_id == Policy.target_id,
                        AccountListMember.account_id == Account.id,
                    )
                    .correlate(Policy, Account),
                ),
            ),
        )
    )


def _usage_pct() -> ColumnElement[Any]:
    return case(
        (
            and_(Account.quota_bytes > 0, Account.used_bytes.is_not(None)),
            cast(Account.used_bytes, Float) * 100.0 / cast(Account.quota_bytes, Float),
        ),
        else_=None,
    )


def _snapshot_count() -> ColumnElement[Any]:
    snap = aliased(Snapshot)
    return (
        select(func.count())
        .select_from(snap)
        .where(snap.account_id == Account.id, snap.status.not_in(UNUSABLE))
        .correlate(Account)
        .scalar_subquery()
    )


def _protected_24h() -> ColumnElement[Any]:
    """A complete snapshot taken in the last 24 hours (the dashboard's "protected")."""
    snap = aliased(Snapshot)
    return exists().where(
        snap.account_id == Account.id,
        snap.status == SnapshotStatus.COMPLETE,
        snap.taken_at >= func.now() - timedelta(hours=24),
    )


def _profile_field(name: str) -> Field:
    return Field("text", lambda s: Account.profile[name].astext)


FIELDS: dict[str, Field] = {
    "email": Field("text", lambda s: Account.email),
    "display_name": Field("text", lambda s: Account.display_name),
    "first_name": Field("text", lambda s: Account.first_name),
    "last_name": Field("text", lambda s: Account.last_name),
    "aliases": Field("text", lambda s: cast(Account.aliases, Text)),
    "domain": Field("text", lambda s: Domain.name),
    "status": Field("choice", lambda s: Account.status),
    "cos": Field("choice", lambda s: Account.cos),
    "is_admin": Field("boolean", lambda s: Account.is_admin),
    "quota_bytes": Field("number", lambda s: Account.quota_bytes),
    "used_bytes": Field("number", lambda s: Account.used_bytes),
    "usage_pct": Field("number", lambda s: _usage_pct()),
    "last_login_at": Field("date", lambda s: Account.last_login_at),
    "carbonio_created_at": Field("date", lambda s: Account.carbonio_created_at),
    "last_seen_at": Field("date", lambda s: Account.last_seen_at),
    "password_changed_at": Field("date", lambda s: Account.password_changed_at),
    "password_expires_at": Field("date", lambda s: Account.password_expires_at),
    "password_must_change": Field("boolean", lambda s: Account.password_must_change),
    "last_backup_at": Field("date", lambda s: s.taken_at),
    "last_backup_status": Field("choice", lambda s: s.status),
    "last_backup_type": Field("choice", lambda s: s.backup_type),
    "snapshot_count": Field("number", lambda s: _snapshot_count()),
    "stored_bytes": Field("number", lambda s: s.size_bytes),
    "policy": Field(
        "text",
        lambda s: func.coalesce(
            _covering_policies()
            .with_only_columns(func.string_agg(Policy.name, literal(", ")))
            .scalar_subquery(),
            "",
        ),
    ),
    "has_policy": Field("boolean", lambda s: exists(_covering_policies())),
    "protected_24h": Field("boolean", lambda s: _protected_24h()),
    "org_unit": Field(
        "text",
        lambda s: (
            select(OrgUnit.name)
            .where(OrgUnit.id == Account.org_unit_id)
            .correlate(Account)
            .scalar_subquery()
        ),
    ),
    **{name: _profile_field(name) for name in PROFILE_FIELDS},
}

OPERATORS: dict[FieldType, set[str]] = {
    "text": {"contains", "not_contains", "eq", "ne", "set", "not_set"},
    "number": {"eq", "ne", "gt", "ge", "lt", "le", "set", "not_set"},
    "date": {"before", "after", "older_days", "within_days", "set", "not_set"},
    "choice": {"in", "not_in", "set", "not_set"},
    "boolean": {"is"},
}


def _like_literal(value: str) -> str:
    escaped = value.lower().replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    return f"%{escaped}%"


def _bad(message: str) -> HTTPException:
    return HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, message)


def _policy_filter(op: str, value: str) -> ColumnElement[bool]:
    """``pol:in:<id>`` / ``pol:not_in:…``: accounts covered by these backup policies."""
    if op not in ("in", "not_in"):
        raise _bad(f"operator {op!r} not allowed on pol")
    try:
        ids = [uuid.UUID(v) for v in value.split(",") if v]
    except ValueError as exc:
        raise _bad(f"invalid policy id: {value!r}") from exc
    if not ids:
        raise _bad("no value for pol")
    covered = exists(_covering_policies(ids))
    return covered if op == "in" else ~covered


def _list_filter(op: str, value: str) -> ColumnElement[bool]:
    """``list:in:<id>,<id>`` / ``list:not_in:…``: members of the account lists."""
    if op not in ("in", "not_in"):
        raise _bad(f"operator {op!r} not allowed on list")
    try:
        ids = [uuid.UUID(v) for v in value.split(",") if v]
    except ValueError as exc:
        raise _bad(f"invalid list id: {value!r}") from exc
    if not ids:
        raise _bad("no value for list")
    member = exists().where(
        AccountListMember.account_id == Account.id, AccountListMember.list_id.in_(ids)
    )
    return member if op == "in" else ~member


def org_descendants(ids: list[uuid.UUID]) -> Any:
    """Subquery: these structures and every structure below them (recursive)."""
    tree = select(OrgUnit.id).where(OrgUnit.id.in_(ids)).cte("org_tree", recursive=True)
    child = aliased(OrgUnit)
    tree = tree.union_all(select(child.id).where(child.parent_id == tree.c.id))
    return select(tree.c.id)


def _path(units: dict[uuid.UUID, OrgUnit], unit_id: uuid.UUID | None) -> list[str]:
    """Names from the top structure down to this one."""
    path: list[str] = []
    seen: set[uuid.UUID] = set()
    while unit_id is not None and unit_id in units and unit_id not in seen:
        seen.add(unit_id)
        path.append(units[unit_id].name)
        unit_id = units[unit_id].parent_id
    return list(reversed(path))


def _org_filter(op: str, value: str) -> ColumnElement[bool]:
    """``org:under:<id>`` (the structure and all below it), ``org:not_under:…``,
    ``org:in:<id>,<id>`` (exactly), ``org:set`` / ``org:not_set`` (assigned or not)."""
    if op == "set":
        return Account.org_unit_id.is_not(None)
    if op == "not_set":
        return Account.org_unit_id.is_(None)
    if op not in ("under", "not_under", "in"):
        raise _bad(f"operator {op!r} not allowed on org")
    try:
        ids = [uuid.UUID(v) for v in value.split(",") if v]
    except ValueError as exc:
        raise _bad(f"invalid structure id: {value!r}") from exc
    if not ids:
        raise _bad("no value for org")
    if op == "in":
        return Account.org_unit_id.in_(ids)
    inside = Account.org_unit_id.in_(org_descendants(ids))
    return inside if op == "under" else or_(~inside, Account.org_unit_id.is_(None))


def parse_filter(raw: str, snap: Any, now: datetime) -> ColumnElement[bool]:
    """``field:operator[:value]`` -> SQL condition (raises 422 on anything unknown)."""
    name, _, rest = raw.partition(":")
    op, _, value = rest.partition(":")
    if name == "list":
        return _list_filter(op, value)
    if name == "pol":
        return _policy_filter(op, value)
    if name == "org":
        return _org_filter(op, value)
    field = FIELDS.get(name)
    if field is None:
        raise _bad(f"unknown filter field {name!r}")
    if op not in OPERATORS[field.type]:
        raise _bad(f"operator {op!r} not allowed on {name}")
    col: ColumnElement[Any] = field.expr(snap)
    if op == "set":
        return col.is_not(None) if field.type != "text" else func.coalesce(col, "") != ""
    if op == "not_set":
        return col.is_(None) if field.type != "text" else func.coalesce(col, "") == ""
    try:
        if field.type == "text":
            if op == "contains":
                return func.lower(func.coalesce(col, "")).like(_like_literal(value), escape="\\")
            if op == "not_contains":
                return ~func.lower(func.coalesce(col, "")).like(_like_literal(value), escape="\\")
            if op == "eq":
                return func.lower(func.coalesce(col, "")) == value.lower()
            return func.lower(func.coalesce(col, "")) != value.lower()
        if field.type == "number":
            number = float(value)
            return {
                "eq": col == number,
                "ne": col != number,
                "gt": col > number,
                "ge": col >= number,
                "lt": col < number,
                "le": col <= number,
            }[op]
        if field.type == "date":
            if op in ("older_days", "within_days"):
                limit = now - timedelta(days=float(value))
                return col < limit if op == "older_days" else col >= limit
            day = datetime.combine(date.fromisoformat(value[:10]), datetime.min.time(), UTC)
            return col < day if op == "before" else col >= day + timedelta(days=1)
        if field.type == "choice":
            values = [v for v in value.split(",") if v]
            if not values:
                raise _bad(f"no value for {name}")
            matches = col.in_(values)
            return matches if op == "in" else or_(~matches, col.is_(None))
        flag = {"true": true(), "false": false()}.get(value.lower())
        if flag is None:
            raise _bad(f"{name} expects true or false")
        return cast(col, Boolean) == flag
    except ValueError as exc:
        raise _bad(f"invalid value for {name}: {value!r}") from exc


class AccountListItem(BaseModel):
    id: uuid.UUID
    email: str
    domain_id: uuid.UUID
    domain: str
    status: AccountStatus
    display_name: str | None
    first_name: str | None
    last_name: str | None
    aliases: list[str]
    cos: str | None
    quota_bytes: int | None
    used_bytes: int | None
    usage_pct: float | None
    is_admin: bool
    last_login_at: datetime | None
    carbonio_created_at: datetime | None
    last_seen_at: datetime | None
    password_changed_at: datetime | None = None
    password_expires_at: datetime | None = None
    password_must_change: bool = False
    last_backup_at: datetime | None
    last_backup_status: SnapshotStatus | None
    last_backup_type: BackupType | None
    snapshot_count: int
    stored_bytes: int | None
    policies: list[str]
    # Account lists (menu Listes) the account belongs to.
    lists: list[str] = PydanticField(default_factory=list)
    # Structure of the organisation, and its path from the top (DR Centre, then Unité Koléa).
    org_unit_id: uuid.UUID | None = None
    org_unit: str | None = None
    org_path: list[str] = PydanticField(default_factory=list)
    # Carbonio profile: title, company, department, phone, mobile, city…
    profile: dict[str, str] = PydanticField(default_factory=dict)


def _conditions(principal: Principal, q: str | None, f: list[str]) -> list[ColumnElement[bool]]:
    """WHERE clauses shared by the list and the groups: scope, search, filters."""
    now = datetime.now(UTC)
    where: list[ColumnElement[bool]] = []
    scope = principal.access.domains(Permission.INVENTORY_READ)
    if scope is not None:
        where.append(Account.domain_id.in_(scope))
    if not any(item.startswith("status:") for item in f):
        where.append(Account.status != AccountStatus.DELETED)  # unless asked for explicitly
    if q:
        pattern = _like_literal(q)
        where.append(
            or_(
                func.lower(Account.email).like(pattern, escape="\\"),
                func.lower(func.coalesce(Account.display_name, "")).like(pattern, escape="\\"),
                func.lower(cast(Account.aliases, Text)).like(pattern, escape="\\"),
                func.lower(cast(Account.profile, Text)).like(pattern, escape="\\"),
            )
        )
    where.extend(parse_filter(item, Snapshot, now) for item in f)
    return where


def matching_ids(principal: Principal, q: str | None, f: list[str]) -> Any:
    """``SELECT account id, domain id`` of the accounts matching a search of the list (with
    the joins the filters need)."""
    latest = latest_snapshots().subquery()
    return (
        select(Account.id, Account.domain_id)
        .join(Domain, Domain.id == Account.domain_id)
        .outerjoin(latest, latest.c.account_id == Account.id)
        .outerjoin(Snapshot, and_(Snapshot.account_id == Account.id, Snapshot.seq == latest.c.seq))
        .where(*_conditions(principal, q, f))
    )


@router.get("/api/accounts", response_model=Page[AccountListItem])
async def list_all_accounts(
    principal: Reader,
    db: DbSession,
    request: Request,
    q: Annotated[
        str | None, Query(max_length=320, description="Search address, name or alias")
    ] = None,
    f: Annotated[
        list[str] | None, Query(max_length=50, description="Filters: field:operator:value")
    ] = None,
    sort: str = "email",
    order: Literal["asc", "desc"] = "asc",
    limit: Annotated[int, Query(ge=1, le=MAX_PAGE)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> Page[AccountListItem]:
    where = _conditions(principal, q, f or [])
    if sort not in FIELDS:
        raise _bad(f"cannot sort on {sort!r}")
    snap = Snapshot
    latest = latest_snapshots().subquery()
    sort_col = FIELDS[sort].expr(snap)
    ordering = sort_col.desc().nulls_last() if order == "desc" else sort_col.asc().nulls_last()

    base = (
        select(
            Account,
            Domain.name,
            Snapshot,
            _usage_pct().label("usage_pct"),
            _snapshot_count().label("snapshot_count"),
            _covering_policies()
            .with_only_columns(func.array_agg(Policy.name))
            .scalar_subquery()
            .label("policies"),
            select(func.array_agg(AccountList.name))
            .select_from(AccountListMember)
            .join(AccountList, AccountList.id == AccountListMember.list_id)
            .where(AccountListMember.account_id == Account.id)
            .correlate(Account)
            .scalar_subquery()
            .label("lists"),
        )
        .join(Domain, Domain.id == Account.domain_id)
        .outerjoin(latest, latest.c.account_id == Account.id)
        .outerjoin(Snapshot, and_(Snapshot.account_id == Account.id, Snapshot.seq == latest.c.seq))
        .where(*where)
    )
    total = await db.scalar(select(func.count()).select_from(base.subquery()))
    rows = await db.execute(base.order_by(ordering, Account.email).limit(limit).offset(offset))
    units = {u.id: u for u in await db.scalars(select(OrgUnit))}
    items = []
    for account, domain_name, s, usage, count, policies, lists in rows:
        items.append(
            AccountListItem(
                id=account.id,
                email=account.email,
                domain_id=account.domain_id,
                domain=domain_name,
                status=account.status,
                display_name=account.display_name,
                first_name=account.first_name,
                last_name=account.last_name,
                aliases=list(account.aliases or []),
                cos=account.cos,
                quota_bytes=account.quota_bytes,
                used_bytes=account.used_bytes,
                usage_pct=round(usage, 1) if usage is not None else None,
                is_admin=account.is_admin,
                last_login_at=account.last_login_at,
                carbonio_created_at=account.carbonio_created_at,
                last_seen_at=account.last_seen_at,
                password_changed_at=account.password_changed_at,
                password_expires_at=account.password_expires_at,
                password_must_change=account.password_must_change,
                last_backup_at=s.taken_at if s else None,
                last_backup_status=s.status if s else None,
                last_backup_type=s.backup_type if s else None,
                snapshot_count=int(count or 0),
                stored_bytes=s.size_bytes if s else None,
                policies=sorted(p for p in (policies or []) if p),
                lists=sorted(x for x in (lists or []) if x),
                org_unit_id=account.org_unit_id,
                org_unit=units[account.org_unit_id].name if account.org_unit_id in units else None,
                org_path=_path(units, account.org_unit_id),
                profile=dict(account.profile or {}),
            )
        )
    return Page(items=items, total=total or 0, limit=limit, offset=offset)


# Fields the list can be grouped by (Odoo "Group by"); dates are grouped by month.
GROUPABLE = [
    "org_unit",
    "domain",
    "status",
    "cos",
    "is_admin",
    "has_policy",
    "policy",
    "last_backup_status",
    "last_backup_type",
    "last_backup_at",
    "last_login_at",
    "carbonio_created_at",
    "password_expires_at",
    "company",
    "department",
    "title",
    "city",
    "state",
    "country",
]


class AccountGroup(BaseModel):
    value: str | None
    count: int
    used_bytes: int
    stored_bytes: int


@router.get("/api/accounts/groups", response_model=list[AccountGroup])
async def account_groups(
    principal: Reader,
    db: DbSession,
    group_by: Annotated[str, Query(max_length=64)],
    q: Annotated[str | None, Query(max_length=320)] = None,
    f: Annotated[list[str] | None, Query(max_length=50)] = None,
) -> list[AccountGroup]:
    """Accounts counted per value of one field, with the same search and filters as the
    list. A date is grouped by month ("2026-03"); an empty value is ``null``."""
    if group_by not in GROUPABLE:
        raise _bad(f"cannot group by {group_by!r}")
    field = FIELDS[group_by]
    col = field.expr(Snapshot)
    if field.type == "date":
        key: ColumnElement[Any] = func.to_char(func.date_trunc("month", col), "YYYY-MM")
    elif field.type == "text":
        key = func.nullif(cast(col, Text), "")
    else:
        key = cast(col, Text)
    latest = latest_snapshots().subquery()
    query = (
        select(
            key.label("value"),
            func.count(),
            func.coalesce(func.sum(Account.used_bytes), 0),
            func.coalesce(func.sum(Snapshot.size_bytes), 0),
        )
        .select_from(Account)
        .join(Domain, Domain.id == Account.domain_id)
        .outerjoin(latest, latest.c.account_id == Account.id)
        .outerjoin(Snapshot, and_(Snapshot.account_id == Account.id, Snapshot.seq == latest.c.seq))
        .where(*_conditions(principal, q, f or []))
        .group_by(key)
        .order_by(key.asc().nulls_last())
        .limit(500)
    )
    return [
        AccountGroup(value=v, count=n, used_bytes=int(used), stored_bytes=int(stored))
        for v, n, used, stored in await db.execute(query)
    ]


class Facets(BaseModel):
    domains: list[dict[str, Any]]
    cos: list[str]
    fields: dict[str, FieldType]
    groupable: list[str] = GROUPABLE


@router.get("/api/accounts/facets", response_model=Facets)
async def account_facets(principal: Reader, db: DbSession) -> Facets:
    """Values for filter dropdowns, within the caller's scope."""
    scope = principal.access.domains(Permission.INVENTORY_READ)
    domains = select(Domain.id, Domain.name).order_by(Domain.name)
    cos = select(Account.cos).where(Account.cos.is_not(None)).distinct().order_by(Account.cos)
    if scope is not None:
        domains = domains.where(Domain.id.in_(scope))
        cos = cos.where(Account.domain_id.in_(scope))
    return Facets(
        domains=[{"id": str(i), "name": n} for i, n in await db.execute(domains)],
        cos=[c for c in await db.scalars(cos) if c],
        fields={name: field.type for name, field in FIELDS.items()},
    )


# ------------------------------------------------------------------ export (« Exporter »)

MAX_EXPORT = 50_000


class ExportColumn(BaseModel):
    key: str = PydanticField(max_length=64)
    label: str = PydanticField(default="", max_length=120)


class AccountExport(BaseModel):
    q: str | None = PydanticField(default=None, max_length=320)
    filters: list[str] = PydanticField(default_factory=list, max_length=50)
    sort: str = "email"
    order: Literal["asc", "desc"] = "asc"
    columns: list[ExportColumn] = PydanticField(min_length=1, max_length=80)
    format: Literal["xlsx", "csv"] = "xlsx"


def _cell(item: dict[str, Any], key: str) -> Any:
    """A spreadsheet value: sizes in MB, dates without seconds, lists joined."""
    value = item.get(key) if key in item else (item.get("profile") or {}).get(key)
    if isinstance(value, list):
        return ", ".join(str(v) for v in value)
    if isinstance(value, bool):
        return "oui" if value else "non"
    if isinstance(value, datetime):
        return value.astimezone(UTC).strftime("%Y-%m-%d %H:%M")
    if isinstance(value, enum.Enum):
        return str(value.value)
    if key.endswith("_bytes") and isinstance(value, int):
        return round(value / 1_048_576, 1)
    return value


def _text(value: Any) -> str:
    """No formula injection when the file is opened in a spreadsheet."""
    text = "" if value is None else str(value).replace("\r", " ").replace("\n", " ")
    return "'" + text if text[:1] in ("=", "+", "-", "@", "\t") else text


def _header(column: ExportColumn) -> str:
    label = column.label.strip() or column.key
    return f"{label} (Mo)" if column.key.endswith("_bytes") else label


@router.post("/api/accounts/export")
async def export_accounts(
    body: AccountExport, principal: Reader, db: DbSession, request: Request
) -> Response:
    """The accounts of the list as filtered on screen, with its visible columns."""
    known = set(AccountListItem.model_fields) | set(PROFILE_FIELDS)
    columns = [c for c in body.columns if c.key in known and c.key not in ("id", "profile")]
    if not columns:
        raise _bad("no exportable column")
    rows: list[list[Any]] = []
    total = 0
    while len(rows) < MAX_EXPORT:
        page = await list_all_accounts(
            principal,
            db,
            request,
            q=body.q,
            f=body.filters,
            sort=body.sort,
            order=body.order,
            limit=MAX_PAGE,
            offset=len(rows),
        )
        total = page.total
        for item in page.items:
            fields = item.model_dump()
            rows.append([_cell(fields, c.key) for c in columns])
        if len(page.items) < MAX_PAGE:
            break
    rows = rows[:MAX_EXPORT]
    headers = [_header(c) for c in columns]
    stamp = datetime.now(UTC).strftime("%Y%m%d-%H%M")
    if body.format == "csv":
        buffer = io.StringIO()
        writer = csv.writer(buffer, delimiter=";")
        writer.writerow(headers)
        writer.writerows([[_text(v) for v in r] for r in rows])
        data = ("﻿" + buffer.getvalue()).encode()
        media = "text/csv; charset=utf-8"
    else:
        from openpyxl import Workbook  # heavy import, only when needed

        workbook = Workbook()
        sheet = workbook.active
        assert sheet is not None  # noqa: S101 - a new workbook has one sheet
        sheet.title = "Comptes"
        sheet.append(headers)
        for r in rows:
            sheet.append([v if isinstance(v, int | float) else _text(v) for v in r])
        sheet.freeze_panes = "A2"
        sheet.auto_filter.ref = sheet.dimensions
        for idx, header in enumerate(headers, start=1):
            letter = sheet.cell(row=1, column=idx).column_letter
            sheet.column_dimensions[letter].width = min(48, max(12, len(header) + 4))
        out = io.BytesIO()
        workbook.save(out)
        data = out.getvalue()
        media = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    await audit.record(
        db,
        action="accounts.export",
        outcome=Outcome.SUCCESS,
        actor_id=str(principal.user.id),
        actor_name=principal.user.username,
        source_ip=client_ip(request),
        details={
            "rows": len(rows),
            "total": total,
            "format": body.format,
            "q": body.q,
            "filters": body.filters,
            "columns": [c.key for c in columns],
        },
    )
    return Response(
        data,
        media_type=media,
        headers={
            "Content-Disposition": f'attachment; filename="comptes-{stamp}.{body.format}"',
            "X-Contacts-Count": str(len(rows)),
            "Cache-Control": "no-store",
        },
    )
