"""Authentication against a directory: the Carbonio LDAP or a Microsoft Active Directory.

Flow: bind with a read-only service account, search the user with an RFC 4515-escaped filter,
then bind as the found DN with the supplied password. ldap3 is synchronous, so callers run
:meth:`LdapAuthenticator.authenticate` in a worker thread.

Carbonio CE: accounts have ``objectClass=zimbraAccount``; administrators carry
``zimbraIsAdminAccount=TRUE``; the directory listens on 389 (StartTLS) on the LDAP master.

Active Directory: users are found by ``sAMAccountName``, ``userPrincipalName`` or ``mail``;
disabled accounts are excluded; access can be limited to the members (direct or nested) of
one group. ``DOMAIN\\user`` is accepted and read as ``user``.
"""

from __future__ import annotations

import logging
import ssl
from collections.abc import Callable
from dataclasses import dataclass
from typing import Literal

from ldap3 import NONE, SUBTREE, Connection, Server, Tls
from ldap3.abstract.entry import Entry
from ldap3.core.exceptions import LDAPException
from ldap3.utils.conv import escape_filter_chars

from ..config import Settings

log = logging.getLogger(__name__)

ConnectionFactory = Callable[[str | None, str | None], Connection]
Kind = Literal["carbonio", "ad"]

AD_USER_FILTER = (
    "(&(objectCategory=person)(objectClass=user)"
    "(!(userAccountControl:1.2.840.113556.1.4.803:=2))"
    "(|(sAMAccountName={username})(userPrincipalName={username})(mail={username})))"
)
# Nested membership (LDAP_MATCHING_RULE_IN_CHAIN).
AD_GROUP_CLAUSE = "(memberOf:1.2.840.113556.1.4.1941:={group})"

_ATTRIBUTES: dict[Kind, tuple[str, str | None]] = {
    # kind: (login attribute, user principal name attribute)
    "carbonio": ("uid", None),
    "ad": ("sAMAccountName", "userPrincipalName"),
}


@dataclass(frozen=True)
class LdapIdentity:
    dn: str
    username: str  # as typed at login (or the search term)
    email: str | None
    display_name: str | None
    login: str | None = None  # uid (Carbonio) or sAMAccountName (AD)
    upn: str | None = None  # userPrincipalName (AD)


@dataclass(frozen=True)
class LdapParams:
    url: str
    user_base: str
    user_filter: str
    bind_dn: str | None = None
    bind_password: str | None = None
    start_tls: bool = False
    ca_file: str | None = None
    ca_pem: str | None = None  # CA certificate(s) given in the web interface
    timeout: float = 10.0
    kind: Kind = "carbonio"
    group_dn: str | None = None

    @classmethod
    def from_settings(cls, settings: Settings) -> LdapParams:
        if not settings.ldap_enabled:
            raise LdapConfigError("LDAP is not configured")
        return cls(
            url=settings.ldap_url or "",
            user_base=settings.ldap_user_base or "",
            user_filter=settings.ldap_user_filter,
            bind_dn=settings.ldap_bind_dn,
            bind_password=settings.ldap_bind_password.get_secret_value()
            if settings.ldap_bind_password
            else None,
            start_tls=settings.ldap_start_tls,
            ca_file=settings.ldap_ca_file,
            timeout=settings.ldap_timeout,
        )

    def filter_template(self) -> str:
        template = self.user_filter or (AD_USER_FILTER if self.kind == "ad" else "")
        if self.group_dn:
            group = AD_GROUP_CLAUSE.replace("{group}", escape_filter_chars(self.group_dn))
            template = f"(&{template}{group})"
        return template


class LdapConfigError(RuntimeError):
    """LDAP is misconfigured (e.g. plain-text transport)."""


def build_filter(template: str, username: str) -> str:
    """Insert the escaped username into the filter template (prevents LDAP injection)."""
    return template.replace("{username}", escape_filter_chars(username))


def short_login(login: str) -> str:
    """``DOMAIN\\user`` -> ``user`` (the NetBIOS form typed on Windows)."""
    return login.rsplit("\\", 1)[-1]


def _default_factory(params: LdapParams) -> ConnectionFactory:
    url = params.url
    use_ssl = url.lower().startswith("ldaps://")
    if not use_ssl and not params.start_tls:
        raise LdapConfigError("LDAP must use ldaps:// or StartTLS")
    tls = Tls(
        validate=ssl.CERT_REQUIRED,
        ca_certs_file=params.ca_file,
        ca_certs_data=params.ca_pem or None,
    )
    server = Server(url, use_ssl=use_ssl, tls=tls, get_info=NONE, connect_timeout=5)

    def connect(user: str | None, password: str | None) -> Connection:
        conn = Connection(
            server,
            user=user,
            password=password,
            receive_timeout=int(params.timeout),
            raise_exceptions=False,
            read_only=True,
        )
        if params.start_tls and not use_ssl:
            conn.open()
            conn.start_tls()
        return conn

    return connect


# Results of a directory that is there but cannot answer: timeLimitExceeded, busy,
# unavailable. Never to be taken for « wrong password » or « unknown user ».
_NO_ANSWER = frozenset({3, 51, 52})


def _check_answer(conn: Connection) -> None:
    result = conn.result or {}
    if result.get("result") in _NO_ANSWER:
        raise DirectoryError(f"directory: {result.get('description')}")


class DirectoryError(RuntimeError):
    """The directory could not be queried (service bind refused, server unreachable...)."""


class LdapAuthenticator:
    def __init__(
        self, settings: Settings | LdapParams, factory: ConnectionFactory | None = None
    ) -> None:
        params = (
            settings if isinstance(settings, LdapParams) else LdapParams.from_settings(settings)
        )
        if not params.url or not params.user_base:
            raise LdapConfigError("LDAP is not configured")
        self.params = params
        self._connect = factory or _default_factory(params)

    @property
    def kind(self) -> Kind:
        return self.params.kind

    def _attributes(self) -> list[str]:
        login, upn = _ATTRIBUTES[self.params.kind]
        return [a for a in (login, upn, "mail", "displayName", "cn") if a]

    def _service(self) -> Connection:
        p = self.params
        service = self._connect(p.bind_dn, p.bind_password)
        if not service.bind():
            log.error("LDAP service bind failed", extra={"result": service.result})
            raise DirectoryError(f"service bind refused: {service.result.get('description')}")
        return service

    def _search(self, service: Connection, ldap_filter: str, limit: int) -> list[Entry]:
        service.search(
            self.params.user_base,
            ldap_filter,
            search_scope=SUBTREE,
            attributes=self._attributes(),
            size_limit=limit,
        )
        _check_answer(service)
        return list(service.entries)

    def _identity(self, entry: Entry, typed: str) -> LdapIdentity:
        login_attr, upn_attr = _ATTRIBUTES[self.params.kind]
        return LdapIdentity(
            dn=entry.entry_dn,
            username=typed,
            email=_first(entry, "mail"),
            display_name=_first(entry, "displayName") or _first(entry, "cn"),
            login=_first(entry, login_attr),
            upn=_first(entry, upn_attr) if upn_attr else None,
        )

    def _term(self, username: str) -> str:
        return short_login(username) if self.params.kind == "ad" else username

    def find(self, username: str) -> LdapIdentity | None:
        """The one entry matching this login (no password check), else None.

        Raises :class:`DirectoryError` when the directory cannot be queried."""
        term = self._term(username.strip())
        if not term:
            return None
        try:
            service = self._service()
            try:
                entries = self._search(
                    service, build_filter(self.params.filter_template(), term), 2
                )
            finally:
                service.unbind()
        except LDAPException as exc:
            raise DirectoryError(repr(exc)) from exc
        return self._identity(entries[0], term) if len(entries) == 1 else None

    def search(self, query: str, limit: int = 25) -> list[LdapIdentity]:
        """Entries whose login, principal name, address or name contain ``query``.

        Uses the login filter (same restrictions: enabled accounts, group) with a substring
        in place of the login. Raises :class:`DirectoryError`."""
        term = self._term(query.strip())
        if len(term) < 2:
            return []
        needle = f"*{escape_filter_chars(term)}*"
        template = self.params.filter_template()
        login_attr, upn_attr = _ATTRIBUTES[self.params.kind]
        names = "".join(
            f"({a}={needle})" for a in (login_attr, upn_attr, "mail", "displayName") if a
        )
        # Every attribute the login filter knows, plus the display name.
        ldap_filter = template.replace("{username}", needle)
        ldap_filter = ldap_filter.replace(f"({login_attr}={needle})", f"(|{names})", 1)
        try:
            service = self._service()
            try:
                entries = self._search(service, ldap_filter, limit)
            finally:
                service.unbind()
        except LDAPException as exc:
            raise DirectoryError(repr(exc)) from exc
        return sorted(
            (self._identity(e, term) for e in entries),
            key=lambda i: (i.login or i.dn).lower(),
        )

    def check(self) -> None:
        """Service bind only (settings test). Raises :class:`DirectoryError`."""
        try:
            self._service().unbind()
        except LDAPException as exc:
            raise DirectoryError(repr(exc)) from exc

    def authenticate(self, username: str, password: str) -> LdapIdentity | None:
        """Return the identity on success, None on bad credentials or unknown user.

        Raises :class:`DirectoryError` when the directory cannot tell (unreachable, service
        account refused): the password may well be right."""
        # An empty password would make an *unauthenticated* simple bind succeed (RFC 4513 §5.1.2).
        if not username or not password:
            return None
        try:
            identity = self.find(username)
            if identity is None:  # unknown, or ambiguous: refuse
                return None
            user = self._connect(identity.dn, password)
            try:
                if not user.bind():
                    _check_answer(user)
                    return None
            finally:
                user.unbind()
        except LDAPException as exc:
            raise DirectoryError(repr(exc)) from exc
        return LdapIdentity(
            dn=identity.dn,
            username=username,
            email=identity.email,
            display_name=identity.display_name,
            login=identity.login,
            upn=identity.upn,
        )


def _first(entry: Entry, attr: str) -> str | None:
    values = entry.entry_attributes_as_dict.get(attr) or []
    return str(values[0]) if values else None
