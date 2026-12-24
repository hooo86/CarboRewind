"""Login logic: local, LDAP or Active Directory credentials (or both, linked), second
factor (TOTP), account lockout, audit."""

from __future__ import annotations

import enum
import logging
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

import anyio
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from .. import audit
from ..config import Settings
from ..db.models import AuthSource, Outcome, User
from ..security import totp
from ..security.passwords import hash_password, needs_rehash, verify_password
from . import directory
from .ldap import (
    ConnectionFactory,
    DirectoryError,
    LdapAuthenticator,
    LdapIdentity,
    short_login,
)

log = logging.getLogger(__name__)


class LoginFailure(enum.StrEnum):
    BAD_CREDENTIALS = "bad_credentials"
    LOCKED = "locked"
    INACTIVE = "inactive"
    NO_ROLE = "no_role"
    OTP_REQUIRED = "otp_required"  # password right, second factor missing: ask for it
    BAD_OTP = "bad_otp"
    DIRECTORY_UNAVAILABLE = "directory_unavailable"  # nobody could check the password
    # Right directory password, but the account is no longer where the link says (moved to
    # another OU, renamed, or replaced by a namesake): an administrator links it again.
    DIRECTORY_MOVED = "directory_moved"


@dataclass
class LoginResult:
    user: User | None
    failure: LoginFailure | None = None


def normalise_username(username: str) -> str:
    return username.strip().lower()


def _lock_duration(settings: Settings, failures: int) -> timedelta:
    """1, 2, 4, 8... times the base minutes once the threshold is reached, capped at 24 h."""
    exponent = max(0, failures - settings.login_max_failures)
    return min(timedelta(minutes=settings.login_lock_base_minutes * 2**exponent), timedelta(days=1))


async def find_login_user(db: AsyncSession, login: str) -> tuple[User | None, bool]:
    """The user a login designates, and whether it was ambiguous.

    Accepted: the CarboRewind username, the linked directory login (``sAMAccountName``,
    ``DOMAIN\\user``), its principal name (UPN) or the e-mail address. A username match wins,
    then a directory match, then the address; two users at the same level match nobody.
    """
    short = short_login(login)
    rows = list(
        await db.scalars(
            select(User)
            .options(selectinload(User.roles))
            .where(
                or_(
                    func.lower(User.username) == login,
                    func.lower(User.ldap_login) == short,
                    func.lower(User.ldap_upn) == login,
                    func.lower(User.email) == login,
                )
            )
            .with_for_update()
        )
    )
    levels = (
        [u for u in rows if u.username.lower() == login],
        [
            u
            for u in rows
            if (u.ldap_login or "").lower() == short or (u.ldap_upn or "").lower() == login
        ],
        [u for u in rows if (u.email or "").lower() == login],
    )
    for level in levels:
        if len(level) == 1:
            return level[0], False
        if level:
            return None, True
    return None, False


def _same_dn(a: str | None, b: str | None) -> bool:
    return (a or "").lower() == (b or "").lower()


def link_identity(user: User, identity: LdapIdentity) -> None:
    user.ldap_dn = identity.dn
    user.ldap_login = (identity.login or "").lower() or None
    user.ldap_upn = (identity.upn or "").lower() or None
    if not user.email and identity.email:
        user.email = identity.email
    if not user.display_name and identity.display_name:
        user.display_name = identity.display_name


async def _provision_username(db: AsyncSession, identity: LdapIdentity, login: str) -> str | None:
    """A free username for a first directory login: its login, else its UPN or address."""
    for candidate in (identity.login, identity.upn, identity.email, login):
        name = (candidate or "").strip().lower()
        if name and not await db.scalar(select(User.id).where(func.lower(User.username) == name)):
            return name
    return None


async def authenticate(
    db: AsyncSession,
    settings: Settings,
    ldap: LdapAuthenticator | None,
    username: str,
    password: str,
    source_ip: str | None,
    otp: str | None = None,
    ldap_factory: ConnectionFactory | None = None,
) -> LoginResult:
    """Check credentials and record the attempt in the audit trail.

    A local user linked to a directory account accepts either password; an LDAP user only
    the directory one. Every failure looks the same to the caller (generic 401) so that the
    response does not reveal whether the account exists, is locked or uses LDAP; the precise
    reason is audited.
    """
    login = normalise_username(username)
    now = datetime.now(UTC)
    user, ambiguous = await find_login_user(db, login)
    directory_auth = await directory.current(db, settings, ldap, ldap_factory)

    async def fail(reason: LoginFailure, target: User | None, **details: str) -> LoginResult:
        await audit.record(
            db,
            action="auth.login",
            outcome=Outcome.FAILURE
            if reason
            in (
                LoginFailure.BAD_CREDENTIALS,
                LoginFailure.BAD_OTP,
                LoginFailure.DIRECTORY_UNAVAILABLE,
            )
            else Outcome.DENIED,
            actor_id=str(target.id) if target else None,
            actor_name=login,
            source_ip=source_ip,
            details={
                "reason": reason.value,
                **details,
                **({"ambiguous": True} if ambiguous else {}),
            },
        )
        return LoginResult(None, reason)

    if user is not None and user.locked_until is not None and user.locked_until > now:
        verify_password(None, password)  # keep timing comparable
        return await fail(LoginFailure.LOCKED, user)

    ok = False
    via: str | None = None
    if user is not None and user.auth_source is AuthSource.LOCAL:
        ok = verify_password(user.password_hash, password)
        if ok:
            via = "local"
            if user.password_hash and needs_rehash(user.password_hash):
                user.password_hash = hash_password(password)
    elif user is None or user.auth_source is not AuthSource.LDAP:
        verify_password(None, password)

    directory_user = user is not None and (
        user.auth_source is AuthSource.LDAP or bool(user.ldap_dn or user.ldap_login)
    )
    if not ok and directory_auth is not None and not ambiguous and (user is None or directory_user):
        term = (user.ldap_login or user.ldap_upn) if user is not None else None
        try:
            identity = await anyio.to_thread.run_sync(
                directory_auth.authenticate, term or username.strip(), password
            )
        except DirectoryError as exc:
            # Not counted as a failure: an outage would lock everybody out, local password
            # included. The limits per address still apply.
            log.error("directory unavailable during a login", extra={"error": str(exc)})
            return await fail(LoginFailure.DIRECTORY_UNAVAILABLE, user)
        if identity is not None and user is not None:
            if user.ldap_dn is None or _same_dn(user.ldap_dn, identity.dn):
                ok, via = True, "directory"
                if user.ldap_dn is None:
                    link_identity(user, identity)
            else:
                return await fail(LoginFailure.DIRECTORY_MOVED, user, dn=identity.dn)
        elif identity is not None:
            linked = await db.scalar(
                select(User)
                .options(selectinload(User.roles))
                .where(func.lower(User.ldap_dn) == identity.dn.lower())
                .with_for_update()
            )
            if linked is not None:
                user, ok, via = linked, True, "directory"
            elif name := await _provision_username(db, identity, login):
                # First directory login: the user is created without any role; a
                # super-admin grants roles, or merges it into an existing local user.
                user = User(
                    username=name,
                    auth_source=AuthSource.LDAP,
                    email=identity.email,
                    display_name=identity.display_name,
                    roles=[],
                )
                link_identity(user, identity)
                db.add(user)
                await db.flush()
                ok, via = True, "directory"

    def count_failure(target: User | None) -> None:
        if target is not None:
            target.failed_logins += 1
            if target.failed_logins >= settings.login_max_failures:
                target.locked_until = now + _lock_duration(settings, target.failed_logins)

    if not ok:
        count_failure(user)
        return await fail(LoginFailure.BAD_CREDENTIALS, user)

    assert user is not None  # noqa: S101 - ok implies a user
    if not user.is_active:
        return await fail(LoginFailure.INACTIVE, user)
    if not user.roles:
        return await fail(LoginFailure.NO_ROLE, user)
    if user.totp_enabled:
        if not otp:
            return await fail(LoginFailure.OTP_REQUIRED, user)  # not a failure: next step
        if not check_second_factor(settings, user, otp):
            count_failure(user)  # the counter is only reset after both factors
            return await fail(LoginFailure.BAD_OTP, user)
    user.failed_logins = 0
    user.locked_until = None

    user.last_login_at = now
    await audit.record(
        db,
        action="auth.login",
        outcome=Outcome.SUCCESS,
        actor_id=str(user.id),
        actor_name=user.username,
        source_ip=source_ip,
        details={
            "auth_source": AuthSource(user.auth_source).value,
            "via": via,
            **({"login": login} if login != user.username.lower() else {}),
        },
    )
    return LoginResult(user)


def check_second_factor(settings: Settings, user: User, code: str) -> bool:
    """A TOTP code (never replayed) or one of the unused recovery codes (consumed)."""
    from ..notifications import SecretKeyError, decrypt

    code = code.strip()
    if any(c.isalpha() for c in code):  # recovery code
        digest = totp.hash_recovery(code)
        if digest in (user.recovery_codes or []):
            user.recovery_codes = [c for c in user.recovery_codes if c != digest]
            return True
        return False
    if not user.totp_secret_enc:
        return False
    try:
        secret = decrypt(settings, user.totp_secret_enc)
    except SecretKeyError:
        return False
    step = totp.verify(secret, code, user.totp_last_step)
    if step is None:
        return False
    user.totp_last_step = step
    return True
