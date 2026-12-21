"""Directory used for logins: Active Directory (or another LDAP) set in the web interface.

Stored in ``app_settings`` (key ``directory``), the service account password encrypted with
the secret key. When it is enabled it replaces the LDAP given by environment variables
(``CARBOREWIND_LDAP_*``), which stays the fallback.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, fields
from typing import Any, Literal

from sqlalchemy import func
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from ..config import Settings
from ..db.models import AppSetting
from .ldap import ConnectionFactory, LdapAuthenticator, LdapConfigError, LdapParams

KEY = "directory"


@dataclass
class DirectoryConfig:
    enabled: bool = False
    kind: Literal["ad", "carbonio"] = "ad"
    url: str = ""
    start_tls: bool = False
    ca_pem: str = ""
    bind_dn: str = ""
    bind_password_enc: str | None = None
    user_base: str = ""
    user_filter: str = ""  # empty: the default filter of the kind
    group_dn: str = ""

    @classmethod
    def from_json(cls, value: dict[str, Any] | None) -> DirectoryConfig:
        known = {f.name for f in fields(cls)}
        return cls(**{k: v for k, v in (value or {}).items() if k in known})

    def to_json(self) -> dict[str, Any]:
        return asdict(self)

    def params(self, settings: Settings) -> LdapParams:
        from ..notifications import decrypt

        return LdapParams(
            url=self.url,
            user_base=self.user_base,
            user_filter=self.user_filter,
            bind_dn=self.bind_dn or None,
            bind_password=decrypt(settings, self.bind_password_enc)
            if self.bind_password_enc
            else None,
            start_tls=self.start_tls,
            ca_pem=self.ca_pem or None,
            timeout=settings.ldap_timeout,
            kind=self.kind,
            group_dn=self.group_dn or None,
        )


async def load(db: AsyncSession) -> DirectoryConfig:
    row = await db.get(AppSetting, KEY)
    return DirectoryConfig.from_json(row.value if row else None)


async def save(db: AsyncSession, cfg: DirectoryConfig) -> None:
    value = cfg.to_json()
    await db.execute(
        insert(AppSetting)
        .values(key=KEY, value=value, updated_at=func.now())
        .on_conflict_do_update(
            index_elements=["key"], set_={"value": value, "updated_at": func.now()}
        )
    )


def build(
    cfg: DirectoryConfig, settings: Settings, factory: ConnectionFactory | None = None
) -> LdapAuthenticator:
    """Raises :class:`LdapConfigError` (incomplete, plain text) or SecretKeyError."""
    if not cfg.url or not cfg.user_base:
        raise LdapConfigError("the directory address and search base are required")
    return LdapAuthenticator(cfg.params(settings), factory)


async def current(
    db: AsyncSession,
    settings: Settings,
    fallback: LdapAuthenticator | None,
    factory: ConnectionFactory | None = None,
) -> LdapAuthenticator | None:
    """The directory to log in with: the one set here when enabled, else ``fallback``."""
    from ..notifications import SecretKeyError

    cfg = await load(db)
    if not cfg.enabled:
        return fallback
    try:
        return build(cfg, settings, factory)
    except (LdapConfigError, SecretKeyError):
        return fallback
