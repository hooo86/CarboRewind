"""``/api/lists``: named lists of accounts (menu Listes).

A list groups accounts across domains (« Direction », « Comptabilité », « Boîtes
partagées »…). A backup policy can target a list (target_type ``list``): it then backs up
the accounts that are in the list at each run, with its own schedule and retention.

Accounts are added in bulk: a selection (ids), pasted addresses (one per line, aliases
recognised) or every account matching a search of the account list (``q`` + ``filters``,
the same syntax as ``/api/account-list``). Each added account must be in a domain where
the user manages policies.
"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import delete, func, or_, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.exc import IntegrityError

from .. import audit
from ..authz import Permission
from ..db.models import (
    Account,
    AccountList,
    AccountListMember,
    AccountStatus,
    Outcome,
    Policy,
    TargetType,
)
from .account_list import matching_ids
from .deps import DbSession, Principal, client_ip, require

router = APIRouter(prefix="/api/lists", tags=["account lists"])

Reader = Annotated[Principal, Depends(require(Permission.INVENTORY_READ))]
Manager = Annotated[Principal, Depends(require(Permission.POLICIES_MANAGE))]
MAX_BULK = 50_000


class ListPolicy(BaseModel):
    id: uuid.UUID
    name: str
    enabled: bool
    schedule: str
    backup_type: str


class ListOut(BaseModel):
    id: uuid.UUID
    name: str
    description: str | None
    count: int
    created_by: str | None
    created_at: datetime
    policies: list[ListPolicy]


async def _out(db: DbSession, rows: list[AccountList]) -> list[ListOut]:
    ids = [r.id for r in rows]
    rows_count = await db.execute(
        select(AccountListMember.list_id, func.count())
        .join(Account, Account.id == AccountListMember.account_id)
        .where(AccountListMember.list_id.in_(ids), Account.status != AccountStatus.DELETED)
        .group_by(AccountListMember.list_id)
    )
    counts = {list_id: int(n) for list_id, n in rows_count}
    policies: dict[uuid.UUID, list[ListPolicy]] = {}
    for p in await db.scalars(
        select(Policy)
        .where(Policy.target_type == TargetType.LIST, Policy.target_id.in_(ids))
        .order_by(Policy.name)
    ):
        assert p.target_id is not None  # noqa: S101 - a list policy has a target
        policies.setdefault(p.target_id, []).append(
            ListPolicy(
                id=p.id,
                name=p.name,
                enabled=p.enabled,
                schedule=p.schedule,
                backup_type=p.backup_type.value,
            )
        )
    return [
        ListOut(
            id=r.id,
            name=r.name,
            description=r.description,
            count=int(counts.get(r.id, 0)),
            created_by=r.created_by,
            created_at=r.created_at,
            policies=policies.get(r.id, []),
        )
        for r in rows
    ]


async def _audit(
    db: DbSession, principal: Principal, request: Request, action: str, row: AccountList, **d: Any
) -> None:
    await audit.record(
        db,
        action=action,
        outcome=Outcome.SUCCESS,
        actor_id=str(principal.user.id),
        actor_name=principal.user.username,
        target_type="account_list",
        target_id=str(row.id),
        source_ip=client_ip(request),
        details={"name": row.name, **d},
    )


async def _get(db: DbSession, list_id: uuid.UUID) -> AccountList:
    row = await db.get(AccountList, list_id, with_for_update=True)
    if row is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "list not found")
    return row


@router.get("", response_model=list[ListOut])
async def get_lists(principal: Reader, db: DbSession) -> list[ListOut]:
    return await _out(db, list(await db.scalars(select(AccountList).order_by(AccountList.name))))


class ListIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1, max_length=255)
    description: str | None = Field(default=None, max_length=2000)


@router.post("", response_model=ListOut, status_code=status.HTTP_201_CREATED)
async def create_list(body: ListIn, principal: Manager, db: DbSession, request: Request) -> ListOut:
    row = AccountList(
        name=body.name.strip(),
        description=(body.description or "").strip() or None,
        created_by=principal.user.username,
    )
    db.add(row)
    try:
        async with db.begin_nested():
            await db.flush()
    except IntegrityError as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, "a list with this name exists") from exc
    await db.refresh(row)
    await _audit(db, principal, request, "list.create", row)
    return (await _out(db, [row]))[0]


class ListPatch(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str | None = Field(default=None, min_length=1, max_length=255)
    description: str | None = Field(default=None, max_length=2000)


@router.patch("/{list_id}", response_model=ListOut)
async def update_list(
    list_id: uuid.UUID, body: ListPatch, principal: Manager, db: DbSession, request: Request
) -> ListOut:
    row = await _get(db, list_id)
    if body.name is not None:
        row.name = body.name.strip()
    if body.description is not None:
        row.description = body.description.strip() or None
    try:
        async with db.begin_nested():
            await db.flush()
    except IntegrityError as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, "a list with this name exists") from exc
    await _audit(db, principal, request, "list.update", row)
    return (await _out(db, [row]))[0]


@router.delete("/{list_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_list(
    list_id: uuid.UUID, principal: Manager, db: DbSession, request: Request
) -> None:
    row = await _get(db, list_id)
    used = list(
        await db.scalars(
            select(Policy.name).where(
                Policy.target_type == TargetType.LIST, Policy.target_id == row.id
            )
        )
    )
    if used:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            f"used by the policy {', '.join(used)}: delete or change it first",
        )
    await _audit(db, principal, request, "list.delete", row)
    await db.delete(row)


class MembersIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    account_ids: list[uuid.UUID] = Field(default_factory=list, max_length=MAX_BULK)
    # Pasted addresses (an alias finds its account).
    emails: list[str] = Field(default_factory=list, max_length=MAX_BULK)
    # Every account matching this search of the account list.
    q: str | None = Field(default=None, max_length=255)
    filters: list[str] | None = Field(default=None, max_length=50)


class MembersOut(BaseModel):
    added: int
    already: int
    refused: int
    unknown: list[str]
    count: int


@router.post("/{list_id}/members", response_model=MembersOut)
async def add_members(
    list_id: uuid.UUID, body: MembersIn, principal: Manager, db: DbSession, request: Request
) -> MembersOut:
    row = await _get(db, list_id)
    wanted, unknown = await resolve_accounts(
        db, principal, body.account_ids, body.emails, body.q, body.filters
    )
    allowed = {
        a: d
        for a, d in wanted.items()
        if principal.access.allows(Permission.POLICIES_MANAGE)
        or principal.access.allows(Permission.POLICIES_MANAGE, d)
    }
    existing = set(
        await db.scalars(
            select(AccountListMember.account_id).where(
                AccountListMember.list_id == row.id,
                AccountListMember.account_id.in_(list(allowed)),
            )
        )
    )
    new = [a for a in allowed if a not in existing]
    for start in range(0, len(new), 5000):
        await db.execute(
            insert(AccountListMember)
            .values([{"list_id": row.id, "account_id": a} for a in new[start : start + 5000]])
            .on_conflict_do_nothing()
        )
    count = await db.scalar(select(func.count()).where(AccountListMember.list_id == row.id))
    await _audit(
        db,
        principal,
        request,
        "list.add",
        row,
        added=len(new),
        refused=len(wanted) - len(allowed),
        unknown=len(unknown),
        by_filter=body.q is not None or body.filters is not None,
    )
    return MembersOut(
        added=len(new),
        already=len(existing),
        refused=len(wanted) - len(allowed),
        unknown=unknown[:200],
        count=int(count or 0),
    )


class RemoveIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    account_ids: list[uuid.UUID] = Field(default_factory=list, max_length=MAX_BULK)
    all: bool = False


@router.post("/{list_id}/members/remove", response_model=MembersOut)
async def remove_members(
    list_id: uuid.UUID, body: RemoveIn, principal: Manager, db: DbSession, request: Request
) -> MembersOut:
    row = await _get(db, list_id)
    query = delete(AccountListMember).where(AccountListMember.list_id == row.id)
    if not principal.access.allows(Permission.POLICIES_MANAGE):
        scope = principal.access.domains(Permission.POLICIES_MANAGE) or set()
        query = query.where(
            AccountListMember.account_id.in_(select(Account.id).where(Account.domain_id.in_(scope)))
        )
    if not body.all:
        if not body.account_ids:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "nothing to remove")
        query = query.where(AccountListMember.account_id.in_(body.account_ids))
    result = await db.execute(query)
    removed = int(result.rowcount or 0)  # type: ignore[attr-defined]
    count = await db.scalar(select(func.count()).where(AccountListMember.list_id == row.id))
    await _audit(db, principal, request, "list.remove", row, removed=removed, all=body.all)
    return MembersOut(added=0, already=0, refused=0, unknown=[], count=int(count or 0))


async def resolve_accounts(
    db: DbSession,
    principal: Principal,
    account_ids: list[uuid.UUID],
    emails_in: list[str],
    q: str | None,
    filters: list[str] | None,
) -> tuple[dict[uuid.UUID, uuid.UUID], list[str]]:
    """Accounts named by ids, pasted addresses (aliases too) or a search of the account
    list: ({account id: domain id}, unknown addresses). Deleted accounts are left out."""
    wanted: dict[uuid.UUID, uuid.UUID] = {}
    if account_ids:
        for a_id, d_id in await db.execute(
            select(Account.id, Account.domain_id).where(
                Account.id.in_(account_ids), Account.status != AccountStatus.DELETED
            )
        ):
            wanted[a_id] = d_id
    unknown: list[str] = []
    emails = sorted({e.strip().lower().strip("<>,;") for e in emails_in if e.strip()})
    if emails:
        found: dict[str, tuple[uuid.UUID, uuid.UUID]] = {}
        for a in await db.scalars(
            select(Account).where(
                Account.status != AccountStatus.DELETED,
                or_(
                    func.lower(Account.email).in_(emails),
                    *[Account.aliases.contains([e]) for e in emails[:500]],
                ),
            )
        ):
            for address in [a.email.lower(), *[x.lower() for x in a.aliases or []]]:
                found[address] = (a.id, a.domain_id)
        for e in emails:
            if e in found:
                wanted[found[e][0]] = found[e][1]
            else:
                unknown.append(e)
    if q is not None or filters is not None:
        query = matching_ids(principal, q, filters or []).limit(MAX_BULK)
        for a_id, d_id in await db.execute(query):
            wanted[a_id] = d_id
    return wanted, unknown
