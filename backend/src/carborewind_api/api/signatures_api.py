"""``/api/signatures``: one e-mail signature set on many mailboxes (menu Signatures).

See :mod:`carborewind_api.signatures`. The template is saved cleaned; ``preview`` renders it
for a few accounts of the target and counts those too long for Carbonio; ``apply`` queues
one ``signature`` action per mailbox, carried out by the agent within minutes. The page
then follows the run (done, failed, personal signature kept).
"""

from __future__ import annotations

import uuid
from dataclasses import asdict
from datetime import UTC, datetime
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import func, insert, select, update

from .. import audit, signatures
from ..authz import Permission
from ..db.models import Account, AccountAction, OrgUnit, Outcome
from .deps import DbSession, Principal, client_ip, require
from .lists import resolve_accounts

router = APIRouter(prefix="/api/signatures", tags=["signatures"])

Admin = Annotated[Principal, Depends(require(Permission.SETTINGS_MANAGE))]


class TemplateIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1, max_length=100)
    html: str = Field(min_length=1, max_length=100_000)
    set_new: bool = True
    set_reply: bool = True
    keep_personal: bool = True
    max_length: int = Field(default=10240, ge=100, le=1_000_000)


class TemplateOut(TemplateIn):
    removed: list[str] = Field(default_factory=list)  # cleaned out on save


class FieldOut(BaseModel):
    key: str
    label: str


class RunError(BaseModel):
    email: str
    error: str


class RunOut(BaseModel):
    batch: str
    op: str
    at: datetime
    by: str | None
    name: str
    total: int
    too_long: int
    pending: int
    done: int
    failed: int
    kept: int  # default left on the user's own signature
    errors: list[RunError]


class SignatureView(BaseModel):
    template: TemplateOut
    fields: list[FieldOut]
    last: RunOut | None


class Target(BaseModel):
    model_config = ConfigDict(extra="forbid")

    mode: Literal["all", "list", "org", "emails"]
    list_id: uuid.UUID | None = None
    org_id: uuid.UUID | None = None
    emails: list[str] = Field(default_factory=list, max_length=50_000)


class PreviewIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    template: TemplateIn
    target: Target
    email: str | None = Field(default=None, max_length=320)  # this account first


class Sample(BaseModel):
    email: str
    html: str
    text: str
    length: int


class PreviewOut(BaseModel):
    count: int
    too_long: list[str]
    unknown: list[str]
    removed: list[str]
    samples: list[Sample]


class ApplyIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    target: Target
    op: Literal["set", "remove"] = "set"
    expected: int = Field(ge=0)  # the count shown by the preview


class ApplyOut(BaseModel):
    queued: int
    too_long: int
    batch: str


def _template(body: TemplateIn) -> tuple[signatures.Template, list[str]]:
    cleaned, removed = signatures.clean(body.html)
    unknown = signatures.unknown_fields(cleaned)
    if unknown:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            f"unknown fields: {', '.join('{{' + u + '}}' for u in unknown)}",
        )
    data = body.model_dump()
    data["html"] = cleaned
    return signatures.Template.from_json(data), removed


async def _targets(
    db: DbSession, principal: Principal, target: Target
) -> tuple[list[Account], list[str]]:
    filters: list[str] | None
    emails: list[str] = []
    if target.mode == "all":
        filters = []
    elif target.mode == "list":
        if target.list_id is None:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "choose a list")
        filters = [f"list:in:{target.list_id}"]
    elif target.mode == "org":
        if target.org_id is None:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "choose a structure")
        filters = [f"org:under:{target.org_id}"]
    else:
        filters, emails = None, target.emails
        if not emails:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "no address given")
    wanted, unknown = await resolve_accounts(db, principal, [], emails, None, filters)
    accounts = [
        a
        for a in await db.scalars(
            select(Account).where(Account.id.in_(list(wanted))).order_by(Account.email)
        )
        if not signatures.SYSTEM.search(a.email)
    ]
    return accounts, unknown


async def _units(db: DbSession) -> dict[uuid.UUID, OrgUnit]:
    return {u.id: u for u in await db.scalars(select(OrgUnit))}


async def _run(db: DbSession) -> RunOut | None:
    run = await signatures.last_run(db)
    if not run:
        return None
    batch = run["batch"]
    in_batch = AccountAction.payload["batch"].astext == batch
    where = (AccountAction.action == "signature", in_batch)
    counts: dict[str, int] = {
        st: int(n)
        for st, n in await db.execute(
            select(AccountAction.status, func.count()).where(*where).group_by("status")
        )
    }
    kept = await db.scalar(
        select(func.count()).where(*where, AccountAction.payload["note"].astext.like("kept%"))
    )
    errors = (
        await db.execute(
            select(Account.email, AccountAction.error)
            .join(Account, Account.id == AccountAction.account_id)
            .where(*where, AccountAction.status == "failed")
            .order_by(Account.email)
            .limit(50)
        )
    ).tuples()
    return RunOut(
        batch=batch,
        op=run.get("op", "set"),
        at=datetime.fromisoformat(run["at"]),
        by=run.get("by"),
        name=run.get("name", ""),
        total=int(run.get("total", 0)),
        too_long=int(run.get("too_long", 0)),
        pending=int(counts.get("pending", 0)),
        done=int(counts.get("done", 0)),
        failed=int(counts.get("failed", 0)),
        kept=int(kept or 0),
        errors=[RunError(email=e, error=err or "") for e, err in errors],
    )


@router.get("", response_model=SignatureView)
async def view(principal: Admin, db: DbSession) -> SignatureView:
    tpl = await signatures.load(db)
    return SignatureView(
        template=TemplateOut(**asdict(tpl)),
        fields=[FieldOut(key=k, label=v) for k, v in signatures.FIELDS.items()],
        last=await _run(db),
    )


@router.put("/template", response_model=TemplateOut)
async def save_template(
    body: TemplateIn, principal: Admin, db: DbSession, request: Request
) -> TemplateOut:
    tpl, removed = _template(body)
    await signatures.save(db, tpl)
    await audit.record(
        db,
        action="signature.template",
        outcome=Outcome.SUCCESS,
        actor_id=str(principal.user.id),
        actor_name=principal.user.username,
        target_type="signature",
        target_id=tpl.name,
        source_ip=client_ip(request),
        details={"removed": removed, "length": len(tpl.html)},
    )
    return TemplateOut(**asdict(tpl), removed=removed)


@router.post("/preview", response_model=PreviewOut)
async def preview(body: PreviewIn, principal: Admin, db: DbSession) -> PreviewOut:
    tpl, removed = _template(body.template)
    accounts, unknown = await _targets(db, principal, body.target)
    units = await _units(db)
    too_long: list[str] = []
    rendered: dict[str, signatures.Rendered] = {}
    for a in accounts:
        r = signatures.for_account(tpl, a, units)
        rendered[a.email] = r
        if r.length > tpl.max_length:
            too_long.append(a.email)
    order = [a.email for a in accounts]
    if body.email:
        wanted = body.email.strip().lower()
        extra = await db.scalar(select(Account).where(func.lower(Account.email) == wanted))
        if extra is not None:
            rendered.setdefault(extra.email, signatures.for_account(tpl, extra, units))
            order = [extra.email, *[e for e in order if e != extra.email]]
    samples = [
        Sample(email=e, html=rendered[e].html, text=rendered[e].text, length=rendered[e].length)
        for e in order[:3]
    ]
    return PreviewOut(
        count=len(accounts),
        too_long=too_long[:100],
        unknown=unknown[:100],
        removed=removed,
        samples=samples,
    )


@router.post("/apply", response_model=ApplyOut, status_code=status.HTTP_202_ACCEPTED)
async def apply(body: ApplyIn, principal: Admin, db: DbSession, request: Request) -> ApplyOut:
    tpl = await signatures.load(db)
    accounts, _ = await _targets(db, principal, body.target)
    if len(accounts) != body.expected:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            f"the target now has {len(accounts)} mailboxes, not {body.expected}: preview again",
        )
    if not accounts:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "no mailbox to change")
    units = await _units(db) if body.op == "set" else {}
    batch = uuid.uuid4().hex
    now = datetime.now(UTC)
    rows: list[dict[str, Any]] = []
    too_long = 0
    for a in accounts:
        payload: dict[str, Any] = {"batch": batch, "op": body.op, "name": tpl.name}
        row: dict[str, Any] = {
            "account_id": a.id,
            "action": "signature",
            "status": "pending",
            "error": None,
            "done_at": None,
        }
        if body.op == "set":
            r = signatures.for_account(tpl, a, units)
            if r.length > tpl.max_length:
                too_long += 1
                row.update(
                    status="failed",
                    error=f"too long: {r.length} > {tpl.max_length} characters",
                    done_at=now,
                )
            payload.update(
                html=r.html,
                text=r.text,
                new=tpl.set_new,
                reply=tpl.set_reply,
                keep_personal=tpl.keep_personal,
            )
        row["payload"] = payload
        row["created_by"] = principal.user.id
        row["reason"] = f"signature {body.op}: {tpl.name}"[:500]
        rows.append(row)
    ids = [a.id for a in accounts]
    for start in range(0, len(ids), 5000):  # a newer signature replaces a waiting one
        await db.execute(
            update(AccountAction)
            .where(
                AccountAction.action == "signature",
                AccountAction.status == "pending",
                AccountAction.account_id.in_(ids[start : start + 5000]),
            )
            .values(status="failed", error="superseded", done_at=now)
        )
    for start in range(0, len(rows), 2000):
        await db.execute(insert(AccountAction), rows[start : start + 2000])
    await signatures.save_run(
        db,
        {
            "batch": batch,
            "op": body.op,
            "at": now.isoformat(),
            "by": principal.user.username,
            "name": tpl.name,
            "total": len(rows),
            "too_long": too_long,
        },
    )
    await audit.record(
        db,
        action=f"signature.{body.op}",
        outcome=Outcome.SUCCESS,
        actor_id=str(principal.user.id),
        actor_name=principal.user.username,
        target_type="signature",
        target_id=tpl.name,
        source_ip=client_ip(request),
        details={
            "batch": batch,
            "target": body.target.model_dump(mode="json", exclude={"emails"}),
            "mailboxes": len(rows),
            "too_long": too_long,
        },
    )
    return ApplyOut(queued=len(rows) - too_long, too_long=too_long, batch=batch)
