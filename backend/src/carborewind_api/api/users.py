"""``/api/users``: administration of CarboRewind users and role assignments (super-admin)."""

from __future__ import annotations

import re
import uuid
from datetime import UTC, datetime
from typing import Annotated

import anyio
from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from pydantic import BaseModel, ConfigDict, Field, model_validator
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import selectinload

from .. import audit
from ..auth import directory
from ..auth.ldap import DirectoryError, LdapAuthenticator, LdapConfigError
from ..auth.service import link_identity, normalise_username
from ..auth.sessions import revoke_all_sessions
from ..authz import Permission
from ..db.models import AuthSource, Domain, OrgUnit, Outcome, Role, RoleAssignment, User
from ..security.passwords import WeakPasswordError, hash_password
from .deps import AppSettings, DbSession, Principal, client_ip, require
from .schemas import MAX_PAGE, Page, UserOut

router = APIRouter(prefix="/api/users", tags=["users"])

Admin = Annotated[Principal, Depends(require(Permission.USERS_MANAGE))]

USERNAME_PATTERN = r"^[a-z0-9][a-z0-9._@+-]{0,254}$"


class UserCreate(BaseModel):
    """Create a local account, or pre-register an LDAP account (no password)."""

    model_config = ConfigDict(extra="forbid")

    username: str = Field(min_length=1, max_length=255)
    auth_source: AuthSource = AuthSource.LOCAL
    password: str | None = Field(default=None, max_length=1024, repr=False)
    display_name: str | None = Field(default=None, max_length=255)
    email: str | None = Field(default=None, max_length=320)

    @model_validator(mode="after")
    def _check(self) -> UserCreate:
        self.username = normalise_username(self.username)
        if not re.fullmatch(USERNAME_PATTERN, self.username):
            raise ValueError("invalid username")
        if self.auth_source is AuthSource.OIDC:
            raise ValueError("OIDC accounts are not supported yet")
        if (self.auth_source is AuthSource.LOCAL) != (self.password is not None):
            raise ValueError("a password is required for local accounts, and only for them")
        return self


class UserUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    is_active: bool | None = None
    display_name: str | None = Field(default=None, max_length=255)
    email: str | None = Field(default=None, max_length=320)
    unlock: bool = Field(default=False, description="Clear the failed-login lock")
    # New password for a local account (the user's sessions are closed).
    password: str | None = Field(default=None, max_length=1024, repr=False)
    # Turn the user's two-factor authentication off (lost phone): enrol again at next login.
    reset_2fa: bool = False


class RoleGrant(BaseModel):
    model_config = ConfigDict(extra="forbid")

    role: Role
    domain_id: uuid.UUID | None = None
    # entity_admin only, and always: the structure (with the ones below it) it manages.
    org_unit_id: uuid.UUID | None = None

    @model_validator(mode="after")
    def _check(self) -> RoleGrant:
        if self.role is Role.SUPER_ADMIN and self.domain_id is not None:
            raise ValueError("super_admin is always global")
        if (self.role is Role.ENTITY_ADMIN) != (self.org_unit_id is not None):
            raise ValueError("entity_admin needs a structure, and only entity_admin has one")
        if self.org_unit_id is not None and self.domain_id is not None:
            raise ValueError("a structure or a domain, not both")
        return self


async def _get_user(db: DbSession, user_id: uuid.UUID) -> User:
    user = await db.scalar(
        select(User).options(selectinload(User.roles)).where(User.id == user_id).with_for_update()
    )
    if user is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "user not found")
    return user


async def _active_super_admins(db: DbSession) -> int:
    count = await db.scalar(
        select(func.count(func.distinct(User.id)))
        .join(RoleAssignment, RoleAssignment.user_id == User.id)
        .where(User.is_active.is_(True), RoleAssignment.role == Role.SUPER_ADMIN)
    )
    return int(count or 0)


async def _audit(
    db: DbSession, admin: Principal, request: Request, action: str, user: User, **details: object
) -> None:
    await audit.record(
        db,
        action=action,
        outcome=Outcome.SUCCESS,
        actor_id=str(admin.user.id),
        actor_name=admin.user.username,
        target_type="user",
        target_id=str(user.id),
        source_ip=client_ip(request),
        details={"username": user.username, **details},
    )


@router.get("", response_model=Page[UserOut])
async def list_users(
    admin: Admin,
    db: DbSession,
    limit: Annotated[int, Query(ge=1, le=MAX_PAGE)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> Page[UserOut]:
    total = await db.scalar(select(func.count()).select_from(User))
    users = await db.scalars(
        select(User)
        .options(selectinload(User.roles))
        .order_by(User.username)
        .limit(limit)
        .offset(offset)
    )
    return Page(items=[UserOut.of(u) for u in users], total=total or 0, limit=limit, offset=offset)


class DirectoryEntry(BaseModel):
    dn: str
    login: str | None
    upn: str | None
    email: str | None
    display_name: str | None
    # CarboRewind user already linked to this directory account.
    linked_user: str | None = None
    linked_user_id: uuid.UUID | None = None


class DirectoryLink(BaseModel):
    model_config = ConfigDict(extra="forbid")

    login: str = Field(min_length=1, max_length=320, description="sAMAccountName, UPN or e-mail")


class MergeIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    source_id: uuid.UUID = Field(description="Directory user merged into this local user")


async def _directory(request: Request, db: DbSession, settings: AppSettings) -> LdapAuthenticator:
    from ..notifications import SecretKeyError

    cfg = await directory.load(db)
    factory = getattr(request.app.state, "ldap_factory", None)
    if cfg.enabled:
        try:
            return directory.build(cfg, settings, factory)
        except (LdapConfigError, SecretKeyError) as exc:
            raise HTTPException(status.HTTP_409_CONFLICT, str(exc)) from exc
    if request.app.state.ldap is not None:
        return request.app.state.ldap  # type: ignore[no-any-return]
    raise HTTPException(status.HTTP_409_CONFLICT, "no directory is configured")


@router.get("/directory/search", response_model=list[DirectoryEntry])
async def search_directory(
    admin: Admin,
    db: DbSession,
    settings: AppSettings,
    request: Request,
    q: Annotated[str, Query(min_length=2, max_length=128)],
) -> list[DirectoryEntry]:
    """Accounts of the directory (Active Directory) whose login, UPN, address or name
    contain ``q``, with the CarboRewind user each one is linked to."""
    auth = await _directory(request, db, settings)
    try:
        found = await anyio.to_thread.run_sync(auth.search, q)
    except DirectoryError as exc:
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, f"directory: {exc}") from exc
    dns = [i.dn.lower() for i in found]
    linked = {
        dn.lower(): (uid, name)
        for uid, name, dn in await db.execute(
            select(User.id, User.username, User.ldap_dn).where(func.lower(User.ldap_dn).in_(dns))
        )
        if dn
    }
    return [
        DirectoryEntry(
            dn=i.dn,
            login=i.login,
            upn=i.upn,
            email=i.email,
            display_name=i.display_name,
            linked_user=linked.get(i.dn.lower(), (None, None))[1],
            linked_user_id=linked.get(i.dn.lower(), (None, None))[0],
        )
        for i in found
    ]


@router.post("", response_model=UserOut, status_code=status.HTTP_201_CREATED)
async def create_user(body: UserCreate, admin: Admin, db: DbSession, request: Request) -> UserOut:
    try:
        password_hash = hash_password(body.password) if body.password is not None else None
    except WeakPasswordError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, str(exc)) from exc
    user = User(
        username=body.username,
        auth_source=body.auth_source,
        password_hash=password_hash,
        display_name=body.display_name,
        email=body.email,
        roles=[],
    )
    db.add(user)
    try:
        await db.flush()
    except IntegrityError as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, "username already exists") from exc
    await _audit(db, admin, request, "user.create", user, auth_source=body.auth_source.value)
    return UserOut.of(user)


@router.get("/{user_id}", response_model=UserOut)
async def get_user(user_id: uuid.UUID, admin: Admin, db: DbSession) -> UserOut:
    return UserOut.of(await _get_user(db, user_id))


@router.patch("/{user_id}", response_model=UserOut)
async def update_user(
    user_id: uuid.UUID, body: UserUpdate, admin: Admin, db: DbSession, request: Request
) -> UserOut:
    user = await _get_user(db, user_id)
    changes: dict[str, object] = {}
    if body.is_active is not None and body.is_active != user.is_active:
        if not body.is_active:
            if user.id == admin.user.id:
                raise HTTPException(status.HTTP_409_CONFLICT, "cannot deactivate yourself")
            is_super = any(r.role is Role.SUPER_ADMIN for r in user.roles)
            if is_super and await _active_super_admins(db) <= 1:
                raise HTTPException(status.HTTP_409_CONFLICT, "last active super_admin")
            changes["sessions_revoked"] = await revoke_all_sessions(db, user.id)
        user.is_active = body.is_active
        changes["is_active"] = body.is_active
    for field in ("display_name", "email"):
        value = getattr(body, field)
        if value is not None and value != getattr(user, field):
            setattr(user, field, value)
            changes[field] = value
    if body.unlock and (user.locked_until or user.failed_logins):
        user.locked_until = None
        user.failed_logins = 0
        changes["unlocked"] = True
    if body.password is not None:
        try:
            user.password_hash = hash_password(body.password)
        except WeakPasswordError as exc:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, str(exc)) from exc
        if user.auth_source is AuthSource.LDAP:
            # A directory user gets a local password too: it logs in with either one.
            user.auth_source = AuthSource.LOCAL
            if not user.ldap_dn and not user.ldap_login:
                user.ldap_login = user.username
            changes["local_password_added"] = True
        user.password_changed_at = datetime.now(UTC)
        changes["password_reset"] = True
        changes["sessions_revoked"] = await revoke_all_sessions(db, user.id)
    if body.reset_2fa and (user.totp_enabled or user.totp_secret_enc):
        user.totp_enabled, user.totp_secret_enc, user.recovery_codes = False, None, []
        user.totp_last_step = None
        changes["2fa_reset"] = True
        changes["sessions_revoked"] = await revoke_all_sessions(db, user.id)
    if changes:
        await _audit(db, admin, request, "user.update", user, changes=changes)
    return UserOut.of(user)


@router.post("/{user_id}/directory", response_model=UserOut)
async def link_directory(
    user_id: uuid.UUID,
    body: DirectoryLink,
    admin: Admin,
    db: DbSession,
    settings: AppSettings,
    request: Request,
) -> UserOut:
    """Link a directory (Active Directory) account to this user: it then logs in with its
    local password or the directory one, by username, e-mail, login or UPN."""
    user = await _get_user(db, user_id)
    auth = await _directory(request, db, settings)
    try:
        identity = await anyio.to_thread.run_sync(auth.find, body.login)
    except DirectoryError as exc:
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, f"directory: {exc}") from exc
    if identity is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "not found in the directory")
    other = await db.scalar(
        select(User).where(func.lower(User.ldap_dn) == identity.dn.lower(), User.id != user.id)
    )
    if other is not None:
        raise HTTPException(
            status.HTTP_409_CONFLICT, f"already linked to {other.username}: merge the two users"
        )
    link_identity(user, identity)
    await db.flush()
    await _audit(
        db, admin, request, "user.directory_link", user, dn=identity.dn, login=identity.login
    )
    return UserOut.of(user)


@router.delete("/{user_id}/directory", response_model=UserOut)
async def unlink_directory(
    user_id: uuid.UUID, admin: Admin, db: DbSession, request: Request
) -> UserOut:
    """Remove the directory link: only the local password is accepted afterwards."""
    user = await _get_user(db, user_id)
    if user.auth_source is not AuthSource.LOCAL:
        raise HTTPException(
            status.HTTP_409_CONFLICT, "a directory user needs a local password before unlinking"
        )
    if not (user.ldap_dn or user.ldap_login):
        raise HTTPException(status.HTTP_409_CONFLICT, "not linked to the directory")
    dn = user.ldap_dn
    user.ldap_dn = user.ldap_login = user.ldap_upn = None
    revoked = await revoke_all_sessions(db, user.id)
    await _audit(db, admin, request, "user.directory_unlink", user, dn=dn, sessions_revoked=revoked)
    return UserOut.of(user)


@router.post("/{user_id}/merge", response_model=UserOut)
async def merge_user(
    user_id: uuid.UUID, body: MergeIn, admin: Admin, db: DbSession, request: Request
) -> UserOut:
    """Merge a directory user (created at its first Active Directory login) into this local
    user: the local user takes its directory link and its roles, and the directory user is
    deleted (its audit trail stays). The local user then logs in with either password."""
    user = await _get_user(db, user_id)
    if body.source_id == user.id:
        raise HTTPException(status.HTTP_409_CONFLICT, "cannot merge a user into itself")
    source = await _get_user(db, body.source_id)
    if user.auth_source is not AuthSource.LOCAL:
        raise HTTPException(status.HTTP_409_CONFLICT, "merge into a local user")
    if not (source.ldap_dn or source.ldap_login or source.auth_source is AuthSource.LDAP):
        raise HTTPException(status.HTTP_409_CONFLICT, "the merged user has no directory account")
    if source.id == admin.user.id:
        raise HTTPException(status.HTTP_409_CONFLICT, "cannot merge yourself away")
    if user.ldap_dn and source.ldap_dn and user.ldap_dn.lower() != source.ldap_dn.lower():
        raise HTTPException(status.HTTP_409_CONFLICT, "already linked to another directory account")
    dn, login = source.ldap_dn, source.ldap_login or source.username
    upn, email, name = source.ldap_upn, source.email, source.display_name
    grants = [(r.role, r.domain_id, r.org_unit_id) for r in source.roles]
    revoked = await revoke_all_sessions(db, source.id)
    await _audit(db, admin, request, "user.delete", source, merged_into=user.username)
    await db.delete(source)
    await db.flush()  # free the directory link before giving it to the local user
    user.ldap_dn = dn or user.ldap_dn
    user.ldap_login = login.lower()
    user.ldap_upn = upn or user.ldap_upn
    user.email = user.email or email
    user.display_name = user.display_name or name
    have = {(r.role, r.domain_id, r.org_unit_id) for r in user.roles}
    added = []
    for role, domain_id, org_unit_id in grants:
        if (role, domain_id, org_unit_id) not in have:
            user.roles.append(
                RoleAssignment(role=role, domain_id=domain_id, org_unit_id=org_unit_id)
            )
            have.add((role, domain_id, org_unit_id))
            added.append(role.value)
    await db.flush()
    await _audit(
        db,
        admin,
        request,
        "user.merge",
        user,
        merged=str(body.source_id),
        dn=dn,
        login=login,
        roles_added=added,
        sessions_revoked=revoked,
    )
    return UserOut.of(user)


@router.post("/{user_id}/roles", response_model=UserOut, status_code=status.HTTP_201_CREATED)
async def grant_role(
    user_id: uuid.UUID, body: RoleGrant, admin: Admin, db: DbSession, request: Request
) -> UserOut:
    user = await _get_user(db, user_id)
    if body.domain_id is not None and await db.get(Domain, body.domain_id) is None:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "unknown domain")
    if body.org_unit_id is not None and await db.get(OrgUnit, body.org_unit_id) is None:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "unknown structure")
    if any(
        r.role is body.role and r.domain_id == body.domain_id and r.org_unit_id == body.org_unit_id
        for r in user.roles
    ):
        raise HTTPException(status.HTTP_409_CONFLICT, "role already granted")
    user.roles.append(
        RoleAssignment(role=body.role, domain_id=body.domain_id, org_unit_id=body.org_unit_id)
    )
    await db.flush()
    await _audit(
        db,
        admin,
        request,
        "user.role.grant",
        user,
        role=body.role.value,
        domain_id=str(body.domain_id) if body.domain_id else None,
        org_unit_id=str(body.org_unit_id) if body.org_unit_id else None,
    )
    return UserOut.of(user)


@router.delete("/{user_id}/roles/{assignment_id}", response_model=UserOut)
async def revoke_role(
    user_id: uuid.UUID, assignment_id: uuid.UUID, admin: Admin, db: DbSession, request: Request
) -> UserOut:
    user = await _get_user(db, user_id)
    assignment = next((r for r in user.roles if r.id == assignment_id), None)
    if assignment is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "role assignment not found")
    if (
        assignment.role is Role.SUPER_ADMIN
        and user.is_active
        and sum(r.role is Role.SUPER_ADMIN for r in user.roles) == 1
        and await _active_super_admins(db) <= 1
    ):
        raise HTTPException(status.HTTP_409_CONFLICT, "last active super_admin")
    user.roles.remove(assignment)
    await db.flush()
    # Sessions carry the old permissions only through the DB lookup, but revoking forces a
    # fresh login so the change is unambiguous for the user.
    revoked = await revoke_all_sessions(db, user.id)
    await _audit(
        db,
        admin,
        request,
        "user.role.revoke",
        user,
        role=assignment.role.value,
        domain_id=str(assignment.domain_id) if assignment.domain_id else None,
        org_unit_id=str(assignment.org_unit_id) if assignment.org_unit_id else None,
        sessions_revoked=revoked,
    )
    return UserOut.of(user)


@router.delete("/{user_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_user(user_id: uuid.UUID, admin: Admin, db: DbSession, request: Request) -> None:
    """Delete an access account (its audit trail stays). Not yourself, not the last
    active super-administrator."""
    user = await _get_user(db, user_id)
    if user.id == admin.user.id:
        raise HTTPException(status.HTTP_409_CONFLICT, "cannot delete yourself")
    if (
        user.is_active
        and any(r.role is Role.SUPER_ADMIN for r in user.roles)
        and await _active_super_admins(db) <= 1
    ):
        raise HTTPException(status.HTTP_409_CONFLICT, "last active super_admin")
    await _audit(db, admin, request, "user.delete", user)
    await db.delete(user)
