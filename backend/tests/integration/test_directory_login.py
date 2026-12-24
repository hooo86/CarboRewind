"""Active Directory: settings, login by sAMAccountName / UPN / e-mail, local user linked to a
directory account (either password), merge of a directory user into a local user."""

from __future__ import annotations

import uuid
from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient
from ldap3 import Connection
from ldap3.core.exceptions import LDAPSocketOpenError
from sqlalchemy import Engine, delete, select
from sqlalchemy.orm import Session

from carborewind_api.config import Settings
from carborewind_api.db.models import (
    AppSetting,
    AuditEvent,
    AuthSource,
    Role,
    RoleAssignment,
    User,
)
from carborewind_api.main import create_app
from carborewind_api.security.passwords import hash_password

from ..conftest import AD_BASE, AD_FILTER, AD_SERVICE_DN, HSERIAK_DN, Factory

pytestmark = pytest.mark.integration

PASSWORD = "a-long-enough-password"
AD_PASSWORD = "ad-password-123"


@pytest.fixture
def api(migrated: str, engine: Engine, ad_factory: Factory) -> Iterator[TestClient]:
    settings = Settings(
        environment="test",
        database_url=migrated,
        secret_key="d" * 40,
        login_ip_limit=500,
    )
    with Session(engine) as s, s.begin():
        s.execute(delete(AppSetting).where(AppSetting.key == "directory"))
        s.execute(delete(User).where(User.ldap_dn.is_not(None)))
    app = create_app(settings)
    with TestClient(app, base_url="https://testserver") as client:
        app.state.ldap_factory = ad_factory
        yield client


def _login(api: TestClient, username: str, password: str):  # type: ignore[no-untyped-def]
    api.cookies.clear()
    return api.post("/api/auth/login", json={"username": username, "password": password})


def _admin(api: TestClient, engine: Engine) -> dict[str, str]:
    name = f"adm{uuid.uuid4().hex[:8]}"
    with Session(engine) as s, s.begin():
        s.add(
            User(
                username=name,
                auth_source=AuthSource.LOCAL,
                password_hash=hash_password(PASSWORD),
                roles=[RoleAssignment(role=Role.SUPER_ADMIN)],
            )
        )
    r = _login(api, name, PASSWORD)
    assert r.status_code == 200
    return {"X-CSRF-Token": r.json()["csrf_token"]}


def _configure(api: TestClient, h: dict[str, str], **extra: object) -> dict[str, object]:
    body = {
        "enabled": True,
        "kind": "ad",
        "url": "ldaps://dc1.corp.test",
        "bind_dn": AD_SERVICE_DN,
        "bind_password": "svc-secret",
        "user_base": AD_BASE,
        "user_filter": AD_FILTER,
        **extra,
    }
    r = api.put("/api/settings/directory", json=body, headers=h)
    assert r.status_code == 200, r.text
    return r.json()  # type: ignore[no-any-return]


def test_directory_settings_and_test(api: TestClient, engine: Engine) -> None:
    h = _admin(api, engine)
    out = api.get("/api/settings/directory").json()
    assert out["enabled"] is False and "sAMAccountName" in out["default_filter"]
    bad = {"enabled": True, "url": "ldap://dc1.corp.test", "user_base": AD_BASE}
    assert api.put("/api/settings/directory", json=bad, headers=h).status_code == 422
    r = api.put("/api/settings/directory", json={"user_filter": "(uid=x)"}, headers=h)
    assert r.status_code == 422
    out = _configure(api, h)
    assert out["bind_password_set"] is True and "bind_password" not in out
    with Session(engine) as s:
        stored = s.get(AppSetting, "directory")
        assert stored is not None and "svc-secret" not in str(stored.value)
    # Keep the stored password when none is sent.
    again = api.put(
        "/api/settings/directory", json={**bad, "url": "ldaps://dc1.corp.test"}, headers=h
    )
    assert again.json()["bind_password_set"] is True
    _configure(api, h)
    r = api.post("/api/settings/directory/test", json={}, headers=h).json()
    assert r == {"ok": True, "error": None, "found": None}
    r = api.post("/api/settings/directory/test", json={"login": "CORP\\kbel"}, headers=h).json()
    assert r["ok"] and r["found"]["upn"] == "kbel@corp.test"
    r = api.post("/api/settings/directory/test", json={"login": "ghost"}, headers=h).json()
    assert not r["ok"] and "not found" in r["error"]


def test_linked_local_user_logs_in_with_either_password(api: TestClient, engine: Engine) -> None:
    h = _admin(api, engine)
    _configure(api, h)
    local = api.post(
        "/api/users",
        json={"username": f"loc{uuid.uuid4().hex[:6]}", "password": PASSWORD},
        headers=h,
    ).json()
    api.post(f"/api/users/{local['id']}/roles", json={"role": "viewer"}, headers=h)
    # Before linking: the AD password is refused for the local user.
    assert _login(api, local["username"], AD_PASSWORD).status_code == 401

    h = _admin(api, engine)
    found = api.get("/api/users/directory/search", params={"q": "seriak"}).json()
    assert [(e["login"], e["linked_user"]) for e in found] == [("hseriak", None)]
    r = api.post(f"/api/users/{local['id']}/directory", json={"login": "ghost"}, headers=h)
    assert r.status_code == 404
    r = api.post(
        f"/api/users/{local['id']}/directory", json={"login": "hseriak@corp.test"}, headers=h
    )
    assert r.status_code == 200, r.text
    linked = r.json()
    assert (linked["ldap_dn"], linked["ldap_login"]) == (HSERIAK_DN, "hseriak")
    assert linked["email"] == "h.seriak@corp.test"  # filled from the directory
    found = api.get("/api/users/directory/search", params={"q": "seriak"}).json()
    assert found[0]["linked_user"] == local["username"]

    for login, password in (
        (local["username"], PASSWORD),
        (local["username"], AD_PASSWORD),
        ("hseriak", PASSWORD),
        ("CORP\\hseriak", AD_PASSWORD),
        ("HSeriak@corp.test", AD_PASSWORD),
        ("h.seriak@corp.test", PASSWORD),
    ):
        r = _login(api, login, password)
        assert r.status_code == 200, (login, password, r.text)
        assert r.json()["user"]["username"] == local["username"]
    assert _login(api, "hseriak", "kbel-password-123").status_code == 401
    with Session(engine) as s:
        vias = [
            e.details.get("via")
            for e in s.scalars(
                select(AuditEvent).where(
                    AuditEvent.action == "auth.login",
                    AuditEvent.actor_name == local["username"],
                )
            )
        ]
    assert vias.count("local") == 3 and vias.count("directory") == 3

    # Another user cannot take the same directory account; unlinking keeps the local one.
    h = _admin(api, engine)
    other = api.post(
        "/api/users",
        json={"username": f"oth{uuid.uuid4().hex[:6]}", "password": PASSWORD},
        headers=h,
    ).json()
    r = api.post(f"/api/users/{other['id']}/directory", json={"login": "hseriak"}, headers=h)
    assert r.status_code == 409 and "merge" in r.json()["detail"]
    assert api.delete(f"/api/users/{local['id']}/directory", headers=h).status_code == 200
    assert _login(api, "hseriak", AD_PASSWORD).status_code == 401
    assert _login(api, local["username"], PASSWORD).status_code == 200


def test_directory_user_merged_into_local_user(api: TestClient, engine: Engine) -> None:
    h = _admin(api, engine)
    _configure(api, h)
    # First AD login: a user is created without any role (refused until granted).
    assert _login(api, "kbel@corp.test", "kbel-password-123").status_code == 401
    with Session(engine) as s:
        ad_user = s.scalar(select(User).where(User.username == "kbel"))
        assert ad_user is not None and ad_user.auth_source == AuthSource.LDAP
        assert ad_user.ldap_upn == "kbel@corp.test"
        ad_id = ad_user.id
    h = _admin(api, engine)
    api.post(f"/api/users/{ad_id}/roles", json={"role": "restore_operator"}, headers=h)
    local = api.post(
        "/api/users",
        json={"username": f"karim{uuid.uuid4().hex[:4]}", "password": PASSWORD},
        headers=h,
    ).json()
    api.post(f"/api/users/{local['id']}/roles", json={"role": "viewer"}, headers=h)
    # Merge into the directory user (not local) is refused; into the local user works.
    r = api.post(f"/api/users/{ad_id}/merge", json={"source_id": local["id"]}, headers=h)
    assert r.status_code == 409
    r = api.post(f"/api/users/{local['id']}/merge", json={"source_id": str(ad_id)}, headers=h)
    assert r.status_code == 200, r.text
    merged = r.json()
    assert merged["ldap_login"] == "kbel"
    assert sorted(x["role"] for x in merged["roles"]) == ["restore_operator", "viewer"]
    assert api.get(f"/api/users/{ad_id}").status_code == 404
    for login, password in (("kbel", "kbel-password-123"), (local["username"], PASSWORD)):
        r = _login(api, login, password)
        assert r.status_code == 200 and r.json()["user"]["username"] == local["username"]


def test_directory_user_gets_a_local_password(api: TestClient, engine: Engine) -> None:
    h = _admin(api, engine)
    _configure(api, h)
    assert _login(api, "hseriak", AD_PASSWORD).status_code == 401  # provisioned, no role
    with Session(engine) as s:
        user_id = s.scalar(select(User.id).where(User.username == "hseriak"))
    h = _admin(api, engine)
    api.post(f"/api/users/{user_id}/roles", json={"role": "viewer"}, headers=h)
    # Unlinking a directory-only user would lock it out.
    assert api.delete(f"/api/users/{user_id}/directory", headers=h).status_code == 409
    r = api.patch(f"/api/users/{user_id}", json={"password": PASSWORD}, headers=h)
    assert r.status_code == 200 and r.json()["auth_source"] == "local"
    assert _login(api, "hseriak", PASSWORD).status_code == 200
    assert _login(api, "hseriak@corp.test", AD_PASSWORD).status_code == 200


def _last_login(engine: Engine, actor: str) -> dict[str, object]:
    with Session(engine) as s:
        event = s.scalar(
            select(AuditEvent)
            .where(AuditEvent.action == "auth.login", AuditEvent.actor_name == actor)
            .order_by(AuditEvent.id.desc())
            .limit(1)
        )
        assert event is not None
        return event.details


def test_directory_outage_locks_nobody(
    api: TestClient, engine: Engine, ad_factory: Factory
) -> None:
    h = _admin(api, engine)
    _configure(api, h)
    name = f"out{uuid.uuid4().hex[:6]}"
    local = api.post("/api/users", json={"username": name, "password": PASSWORD}, headers=h).json()
    api.post(f"/api/users/{local['id']}/roles", json={"role": "viewer"}, headers=h)
    r = api.post(f"/api/users/{local['id']}/directory", json={"login": "hseriak"}, headers=h)
    assert r.status_code == 200, r.text

    def down(user: str | None, password: str | None) -> Connection:
        raise LDAPSocketOpenError("unable to open socket")

    api.app.state.ldap_factory = down  # type: ignore[attr-defined]
    for _ in range(8):  # more than the lockout threshold
        assert _login(api, name, AD_PASSWORD).status_code == 401
    assert _last_login(engine, name)["reason"] == "directory_unavailable"
    assert _login(api, name, PASSWORD).status_code == 200
    api.app.state.ldap_factory = ad_factory  # type: ignore[attr-defined]
    assert _login(api, name, AD_PASSWORD).status_code == 200
    # A real wrong password is still counted.
    for _ in range(5):
        assert _login(api, name, "wrong-password-123").status_code == 401
    assert _login(api, name, PASSWORD).status_code == 401
    assert _last_login(engine, name)["reason"] == "locked"


def test_moved_directory_account_is_linked_again(api: TestClient, engine: Engine) -> None:
    h = _admin(api, engine)
    _configure(api, h)
    assert _login(api, "hseriak", AD_PASSWORD).status_code == 401  # created, no role
    with Session(engine) as s, s.begin():
        user = s.scalar(select(User).where(User.username == "hseriak"))
        assert user is not None
        user_id = user.id
        user.ldap_dn = "cn=Hocine Seriak,ou=old,dc=corp,dc=test"  # moved since
    h = _admin(api, engine)
    api.post(f"/api/users/{user_id}/roles", json={"role": "viewer"}, headers=h)
    for _ in range(6):
        assert _login(api, "hseriak", AD_PASSWORD).status_code == 401
    assert _last_login(engine, "hseriak") == {"reason": "directory_moved", "dn": HSERIAK_DN}
    h = _admin(api, engine)
    r = api.post(f"/api/users/{user_id}/directory", json={"login": "hseriak"}, headers=h)
    assert r.status_code == 200 and r.json()["ldap_dn"] == HSERIAK_DN
    assert _login(api, "hseriak", AD_PASSWORD).status_code == 200
