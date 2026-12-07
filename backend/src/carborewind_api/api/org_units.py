"""``/api/org-units``: the structures of the organisation (menu Structures).

A tree of structures: head office (DG), regional directions (DR), units, antennas
(``kind`` ``dg`` / ``dr`` / ``unit`` / ``antenna`` / ``other``). Each account belongs to at
most one structure; the account list filters on it (``org:under:<id>`` = the structure and
everything below it) and the Comptes menu has one entry per DG/DR.

The tree is imported from a spreadsheet (``.xlsx`` / ``.csv``, columns Code, Nom, ID
externe, Parent, optionally Type) or edited by hand. Without a Type column the kind comes
from the name (« Direction Générale », « Direction Régionale … », « Unité … »,
« Antenne … »). An antenna whose parent is neither a unit nor a DR is flagged ``needs_parent``
(« à rattacher »).

Accounts are assigned in bulk like the members of a list: a selection, pasted addresses
or every account matching a search of the account list. Editing the tree needs
``settings:manage``; assigning an account needs ``policies:manage`` on its domain.
"""

from __future__ import annotations

import uuid
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import func, select, update
from sqlalchemy.exc import IntegrityError

from .. import audit
from ..authz import Permission
from ..db.models import Account, AccountStatus, OrgUnit, Outcome
from ..migration_tools import MAX_FILE_BYTES, ImportFileError, read_table
from ..org_import import CONTACT_KEYS, FileShapeError, apply_rows, infer_kind
from .account_list import matching_ids
from .deps import DbSession, Principal, client_ip, require
from .lists import MAX_BULK, resolve_accounts

router = APIRouter(prefix="/api/org-units", tags=["org units"])

Reader = Annotated[Principal, Depends(require(Permission.INVENTORY_READ))]
Editor = Annotated[Principal, Depends(require(Permission.SETTINGS_MANAGE))]
Assigner = Annotated[Principal, Depends(require(Permission.POLICIES_MANAGE))]
KIND_PATTERN = "^(dg|dr|unit|antenna|other)$"


class Contact(BaseModel):
    """Contact details of a structure (signatures). Empty: taken from the structure above."""

    model_config = ConfigDict(extra="forbid")

    phone: str = Field(default="", max_length=100)
    fax: str = Field(default="", max_length=100)
    address: str = Field(default="", max_length=500)
    wilaya: str = Field(default="", max_length=100)
    website: str = Field(default="", max_length=255)

    def stored(self) -> dict[str, str]:
        return {k: v.strip() for k, v in self.model_dump().items() if v.strip()}


class OrgUnitOut(BaseModel):
    id: uuid.UUID
    code: str
    name: str
    kind: str
    parent_id: uuid.UUID | None
    external_id: str | None
    contact: dict[str, str] = Field(default_factory=dict)
    path: list[str]
    # Accounts in this structure itself, and in it and everything below it.
    direct: int
    total: int
    # An antenna that is under neither a unit nor a DR (« à rattacher »).
    needs_parent: bool


class OrgTree(BaseModel):
    units: list[OrgUnitOut]
    unassigned: int
    accounts: int


def _ancestors(parents: dict[uuid.UUID, uuid.UUID | None], unit_id: uuid.UUID) -> list[uuid.UUID]:
    """Ids from the parent of ``unit_id`` up to the top (stops on a cycle)."""
    out: list[uuid.UUID] = []
    current = parents.get(unit_id)
    while current is not None and current not in out and current != unit_id:
        out.append(current)
        current = parents.get(current)
    return out


def _has_cycle(parents: dict[uuid.UUID, uuid.UUID | None], unit_id: uuid.UUID) -> bool:
    seen = {unit_id}
    current = parents.get(unit_id)
    while current is not None:
        if current in seen:
            return True
        seen.add(current)
        current = parents.get(current)
    return False


async def _tree(db: DbSession, principal: Principal) -> OrgTree:
    units = list(await db.scalars(select(OrgUnit).order_by(OrgUnit.code, OrgUnit.name)))
    scope = principal.access.domains(Permission.INVENTORY_READ)
    alive = [Account.status != AccountStatus.DELETED]
    if scope is not None:
        alive.append(Account.domain_id.in_(scope))
    direct = {
        u: int(n)
        for u, n in await db.execute(
            select(Account.org_unit_id, func.count()).where(*alive).group_by(Account.org_unit_id)
        )
    }
    by_id = {u.id: u for u in units}
    parents = {u.id: u.parent_id for u in units}
    total = dict.fromkeys(by_id, 0)
    for u in units:
        n = direct.get(u.id, 0)
        total[u.id] += n
        for a in _ancestors(parents, u.id):
            total[a] += n
    out = []
    for u in units:
        path = [by_id[a].name for a in reversed(_ancestors(parents, u.id)) if a in by_id]
        parent = by_id.get(u.parent_id) if u.parent_id else None
        out.append(
            OrgUnitOut(
                id=u.id,
                code=u.code,
                name=u.name,
                kind=u.kind,
                parent_id=u.parent_id,
                external_id=u.external_id,
                contact={k: str(v) for k, v in (u.contact or {}).items() if k in CONTACT_KEYS},
                path=path,
                direct=direct.get(u.id, 0),
                total=total[u.id],
                needs_parent=u.kind == "antenna"
                and (parent is None or parent.kind not in ("unit", "dr")),
            )
        )
    return OrgTree(units=out, unassigned=direct.get(None, 0), accounts=sum(direct.values()))


async def _audit(
    db: DbSession,
    principal: Principal,
    request: Request,
    action: str,
    row: OrgUnit | None,
    **d: Any,
) -> None:
    await audit.record(
        db,
        action=action,
        outcome=Outcome.SUCCESS,
        actor_id=str(principal.user.id),
        actor_name=principal.user.username,
        target_type="org_unit",
        target_id=str(row.id) if row else None,
        source_ip=client_ip(request),
        details={"code": row.code, "name": row.name, **d} if row else d,
    )


async def _get(db: DbSession, unit_id: uuid.UUID) -> OrgUnit:
    row = await db.get(OrgUnit, unit_id, with_for_update=True)
    if row is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "structure not found")
    return row


async def _check_parent(db: DbSession, unit_id: uuid.UUID | None, parent_id: uuid.UUID) -> None:
    parents = {u: p for u, p in await db.execute(select(OrgUnit.id, OrgUnit.parent_id))}
    if parent_id not in parents:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "parent structure not found")
    if unit_id is not None:
        parents[unit_id] = parent_id
        if _has_cycle(parents, unit_id):
            raise HTTPException(
                status.HTTP_422_UNPROCESSABLE_ENTITY,
                "a structure cannot be placed under itself or one of its sub-structures",
            )


async def _flush(db: DbSession) -> None:
    try:
        async with db.begin_nested():
            await db.flush()
    except IntegrityError as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, "a structure with this code exists") from exc


@router.get("", response_model=OrgTree)
async def get_tree(principal: Reader, db: DbSession) -> OrgTree:
    return await _tree(db, principal)


class OrgUnitIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    code: str = Field(min_length=1, max_length=64)
    name: str = Field(min_length=1, max_length=255)
    kind: str | None = Field(default=None, pattern=KIND_PATTERN)
    parent_id: uuid.UUID | None = None
    external_id: str | None = Field(default=None, max_length=255)
    contact: Contact | None = None


@router.post("", response_model=OrgUnitOut, status_code=status.HTTP_201_CREATED)
async def create_unit(
    body: OrgUnitIn, principal: Editor, db: DbSession, request: Request
) -> OrgUnitOut:
    if body.parent_id is not None:
        await _check_parent(db, None, body.parent_id)
    row = OrgUnit(
        code=body.code.strip(),
        name=body.name.strip(),
        kind=body.kind or infer_kind(body.name),
        parent_id=body.parent_id,
        external_id=(body.external_id or "").strip() or None,
        contact=body.contact.stored() if body.contact else {},
    )
    db.add(row)
    await _flush(db)
    await _audit(db, principal, request, "org_unit.create", row)
    return next(u for u in (await _tree(db, principal)).units if u.id == row.id)


class OrgUnitPatch(BaseModel):
    model_config = ConfigDict(extra="forbid")

    code: str | None = Field(default=None, min_length=1, max_length=64)
    name: str | None = Field(default=None, min_length=1, max_length=255)
    kind: str | None = Field(default=None, pattern=KIND_PATTERN)
    # Explicit null moves the structure to the top.
    parent_id: uuid.UUID | None = None
    external_id: str | None = Field(default=None, max_length=255)
    contact: Contact | None = None


@router.patch("/{unit_id}", response_model=OrgUnitOut)
async def update_unit(
    unit_id: uuid.UUID, body: OrgUnitPatch, principal: Editor, db: DbSession, request: Request
) -> OrgUnitOut:
    row = await _get(db, unit_id)
    changes: dict[str, Any] = {}
    if "parent_id" in body.model_fields_set and body.parent_id != row.parent_id:
        if body.parent_id is not None:
            await _check_parent(db, row.id, body.parent_id)
        row.parent_id = body.parent_id
        changes["parent_id"] = str(body.parent_id) if body.parent_id else None
    for name in ("code", "name", "kind"):
        value = getattr(body, name)
        if value is not None and value.strip() != getattr(row, name):
            setattr(row, name, value.strip())
            changes[name] = value.strip()
    if body.external_id is not None:
        row.external_id = body.external_id.strip() or None
    if body.contact is not None and body.contact.stored() != (row.contact or {}):
        row.contact = body.contact.stored()
        changes["contact"] = row.contact
    await _flush(db)
    await _audit(db, principal, request, "org_unit.update", row, changes=changes)
    return next(u for u in (await _tree(db, principal)).units if u.id == row.id)


@router.delete("/{unit_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_unit(
    unit_id: uuid.UUID, principal: Editor, db: DbSession, request: Request
) -> None:
    row = await _get(db, unit_id)
    children = await db.scalar(select(func.count()).where(OrgUnit.parent_id == row.id))
    if children:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            f"{children} structure(s) below it: move or delete them first",
        )
    result = await db.execute(
        update(Account).where(Account.org_unit_id == row.id).values(org_unit_id=None)
    )
    released = int(result.rowcount or 0)  # type: ignore[attr-defined]
    await _audit(db, principal, request, "org_unit.delete", row, released=released)
    await db.delete(row)


class ImportLineError(BaseModel):
    line: int
    message: str


class ImportOut(BaseModel):
    created: int
    updated: int
    errors: list[ImportLineError]
    tree: OrgTree


@router.post("/import", response_model=ImportOut)
async def import_units(principal: Editor, db: DbSession, request: Request) -> ImportOut:
    """Create or update structures from an ``.xlsx`` / ``.csv`` file sent as the raw body.

    One structure per line, matched by Code. Parent: the code (or the name) of another
    structure, of the file or already known. An empty Parent leaves the current one."""
    data = bytearray()
    async for chunk in request.stream():
        data += chunk
        if len(data) > MAX_FILE_BYTES:
            raise HTTPException(status.HTTP_413_REQUEST_ENTITY_TOO_LARGE, "file too large")
    try:
        rows = read_table(bytes(data))
    except ImportFileError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, str(exc)) from exc
    try:
        report = await apply_rows(db, rows)
    except FileShapeError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, str(exc)) from exc
    created, changed = report.created, report.changes
    errors = [ImportLineError(line=e.line, message=e.message) for e in report.errors]
    await _audit(
        db,
        principal,
        request,
        "org_unit.import",
        None,
        created=len(created),
        updated=len(changed),
        errors=len(errors),
    )
    return ImportOut(
        created=len(created),
        updated=len(changed),
        errors=sorted(errors, key=lambda e: e.line)[:200],
        tree=await _tree(db, principal),
    )


class AssignIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    account_ids: list[uuid.UUID] = Field(default_factory=list, max_length=MAX_BULK)
    emails: list[str] = Field(default_factory=list, max_length=MAX_BULK)
    q: str | None = Field(default=None, max_length=255)
    filters: list[str] | None = Field(default=None, max_length=50)


class AssignOut(BaseModel):
    assigned: int
    already: int
    refused: int
    unknown: list[str]
    count: int


def _allowed(principal: Principal, wanted: dict[uuid.UUID, uuid.UUID]) -> list[uuid.UUID]:
    return [a for a, d in wanted.items() if principal.access.allows(Permission.POLICIES_MANAGE, d)]


@router.post("/{unit_id}/accounts", response_model=AssignOut)
async def assign_accounts(
    unit_id: uuid.UUID, body: AssignIn, principal: Assigner, db: DbSession, request: Request
) -> AssignOut:
    """Put accounts in this structure (they leave their previous one)."""
    row = await _get(db, unit_id)
    wanted, unknown = await resolve_accounts(
        db, principal, body.account_ids, body.emails, body.q, body.filters
    )
    allowed = _allowed(principal, wanted)
    already = 0
    assigned = 0
    for start in range(0, len(allowed), 5000):
        chunk = allowed[start : start + 5000]
        already += int(
            await db.scalar(
                select(func.count()).where(Account.id.in_(chunk), Account.org_unit_id == row.id)
            )
            or 0
        )
        result = await db.execute(
            update(Account)
            .where(Account.id.in_(chunk), Account.org_unit_id.is_distinct_from(row.id))
            .values(org_unit_id=row.id)
        )
        assigned += int(result.rowcount or 0)  # type: ignore[attr-defined]
    count = await db.scalar(
        select(func.count()).where(
            Account.org_unit_id == row.id, Account.status != AccountStatus.DELETED
        )
    )
    await _audit(
        db,
        principal,
        request,
        "org_unit.assign",
        row,
        assigned=assigned,
        refused=len(wanted) - len(allowed),
        unknown=len(unknown),
        by_filter=body.q is not None or body.filters is not None,
    )
    return AssignOut(
        assigned=assigned,
        already=already,
        refused=len(wanted) - len(allowed),
        unknown=unknown[:200],
        count=int(count or 0),
    )


@router.post("/unassign", response_model=AssignOut)
async def unassign_accounts(
    body: AssignIn, principal: Assigner, db: DbSession, request: Request
) -> AssignOut:
    """Take accounts out of their structure."""
    wanted, unknown = await resolve_accounts(
        db, principal, body.account_ids, body.emails, body.q, body.filters
    )
    allowed = _allowed(principal, wanted)
    done = 0
    for start in range(0, len(allowed), 5000):
        result = await db.execute(
            update(Account)
            .where(Account.id.in_(allowed[start : start + 5000]), Account.org_unit_id.is_not(None))
            .values(org_unit_id=None)
        )
        done += int(result.rowcount or 0)  # type: ignore[attr-defined]
    await _audit(
        db,
        principal,
        request,
        "org_unit.unassign",
        None,
        released=done,
        refused=len(wanted) - len(allowed),
    )
    unassigned = await db.scalar(
        select(func.count()).select_from(matching_ids(principal, None, ["org:not_set"]).subquery())
    )
    return AssignOut(
        assigned=done,
        already=0,
        refused=len(wanted) - len(allowed),
        unknown=unknown[:200],
        count=int(unassigned or 0),
    )
