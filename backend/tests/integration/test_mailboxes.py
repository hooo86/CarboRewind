"""Entity administrators (IT staff of a DR): their mailboxes only; create, password, quota,
archiving."""

from __future__ import annotations

import uuid

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine, select
from sqlalchemy.orm import Session

from carborewind_api.db.models import (
    Account,
    AccountAction,
    AccountStatus,
    ArchivePolicy,
    AuditEvent,
    AuthSource,
    OrgUnit,
    Role,
    RoleAssignment,
    User,
)
from carborewind_api.security.passwords import hash_password

from .test_mail_traffic import api  # noqa: F401 - fixture
from .test_migrations import PASSWORD, enroll, login

pytestmark = pytest.mark.integration


def _entity_login(api: TestClient, engine: Engine, unit_id: uuid.UUID) -> dict[str, str]:  # noqa: F811
    name = f"it{uuid.uuid4().hex[:8]}"
    with Session(engine) as s, s.begin():
        s.add(
            User(
                username=name,
                auth_source=AuthSource.LOCAL,
                password_hash=hash_password(PASSWORD),
                roles=[RoleAssignment(role=Role.ENTITY_ADMIN, org_unit_id=unit_id)],
            )
        )
    api.cookies.clear()
    r = api.post("/api/auth/login", json={"username": name, "password": PASSWORD})
    return {"X-CSRF-Token": r.json()["csrf_token"]}


def test_entity_admin(api: TestClient, engine: Engine) -> None:  # noqa: F811
    admin = login(api, engine)
    agent = enroll(api, admin)
    tag = uuid.uuid4().hex[:6]
    domain = f"dr{tag}.test"
    emails = {k: f"{k}@{domain}" for k in ("ana", "ben", "cy", "boss")}
    agent.post(
        "/inventory",
        {
            "accounts": [
                {
                    "carbonio_id": f"{k}-{tag}",
                    "email": e,
                    "status": "active",
                    "cos": "default",
                    "quota_bytes": 2 << 30,
                    "is_admin": k == "boss",
                }
                for k, e in emails.items()
            ]
        },
    )
    with Session(engine) as s, s.begin():
        dr = OrgUnit(code=f"{tag}dr", name=f"DR Centre {tag}", kind="dr")
        other = OrgUnit(code=f"{tag}ot", name=f"DR Est {tag}", kind="dr")
        s.add_all([dr, other])
        s.flush()
        unit = OrgUnit(code=f"{tag}u", name=f"Unité {tag}", kind="unit", parent_id=dr.id)
        s.add(unit)
        s.flush()
        rows = {
            a.email: a for a in s.scalars(select(Account).where(Account.email.like(f"%@{domain}")))
        }
        rows[emails["ana"]].org_unit_id = dr.id
        rows[emails["ben"]].org_unit_id = unit.id
        rows[emails["boss"]].org_unit_id = unit.id
        rows[emails["cy"]].org_unit_id = other.id
        ids = {k: rows[e].id for k, e in emails.items()}
        dr_id, unit_id, other_id = dr.id, unit.id, other.id
        policy = ArchivePolicy(name=f"archive {tag}", mode="copy")
        s.add(policy)
        s.flush()
        policy_id = policy.id

    # A grant needs its structure, and only entity_admin takes one.
    r = api.post("/api/users", json={"username": f"n{tag}", "password": PASSWORD}, headers=admin)
    user_id = r.json()["id"]
    bad = api.post(f"/api/users/{user_id}/roles", json={"role": "entity_admin"}, headers=admin)
    assert bad.status_code == 422
    bad = api.post(
        f"/api/users/{user_id}/roles",
        json={"role": "viewer", "org_unit_id": str(dr_id)},
        headers=admin,
    )
    assert bad.status_code == 422
    ok = api.post(
        f"/api/users/{user_id}/roles",
        json={"role": "entity_admin", "org_unit_id": str(dr_id)},
        headers=admin,
    )
    assert ok.status_code == 201, ok.text
    assert ok.json()["roles"][0]["org_unit_id"] == str(dr_id)

    h = _entity_login(api, engine, dr_id)
    # Nothing else of the application.
    assert api.get("/api/accounts", headers=h).status_code == 403
    assert api.get("/api/mail/overview", headers=h).status_code == 403
    assert api.get("/api/archives/policies", headers=h).status_code == 403

    listed = api.get("/api/mailboxes", params={"q": tag}, headers=h).json()
    got = {m["email"] for m in listed["items"]}
    assert got == {emails["ana"], emails["ben"], emails["boss"]}
    under = api.get("/api/mailboxes", params={"unit_id": str(unit_id)}, headers=h).json()
    assert {m["email"] for m in under["items"]} == {emails["ben"], emails["boss"]}
    opts = api.get("/api/mailboxes/options", headers=h).json()
    assert {u["id"] for u in opts["units"]} == {str(dr_id), str(unit_id)}
    assert [d["name"] for d in opts["domains"]] == [domain]
    assert opts["usual_quota_bytes"] == 2 << 30 and "default" in opts["cos"]

    # Password and quota: in scope only, never an administrator's password.
    url = f"/api/mailboxes/{ids['cy']}/password"
    assert api.post(url, json={"password": "Sec-Pass-2026"}, headers=h).status_code == 404
    url = f"/api/mailboxes/{ids['boss']}/password"
    assert api.post(url, json={"password": "Sec-Pass-2026"}, headers=h).status_code == 403
    r = api.post(
        f"/api/mailboxes/{ids['ben']}/password", json={"password": "Sec-Pass-2026"}, headers=h
    )
    assert r.status_code == 200 and r.json()["queued"], r.text
    r = api.post(f"/api/mailboxes/{ids['ana']}/quota", json={"quota_bytes": 5 << 30}, headers=h)
    assert r.json()["queued"]
    assert (
        api.post(
            f"/api/mailboxes/{ids['cy']}/quota", json={"quota_bytes": 1}, headers=h
        ).status_code
        == 404
    )

    # Creation: the structure must be theirs, the address free.
    form = {
        "local_part": "Nadia.Benali",
        "domain_id": opts["domains"][0]["id"],
        "org_unit_id": str(unit_id),
        "first_name": "Nadia",
        "last_name": "Benali",
        "title": "Comptable",
        "phone": "021 00 00",
        "password": "Init-Pass-2026",
        "quota_bytes": 1 << 30,
        "cos": "default",
        "locale": "fr",
        "archive_policy_id": str(policy_id),
    }
    assert (
        api.post(
            "/api/mailboxes", json={**form, "org_unit_id": str(other_id)}, headers=h
        ).status_code
        == 422
    )
    assert (
        api.post("/api/mailboxes", json={**form, "org_unit_id": None}, headers=h).status_code == 422
    )
    assert (
        api.post("/api/mailboxes", json={**form, "local_part": "ana"}, headers=h).status_code == 409
    )
    assert (
        api.post("/api/mailboxes", json={**form, "local_part": "a b"}, headers=h).status_code == 422
    )
    r = api.post("/api/mailboxes", json=form, headers=h)
    assert r.status_code == 201, r.text
    created = r.json()
    new_email = f"nadia.benali@{domain}"
    assert created["email"] == new_email
    listed = api.get("/api/mailboxes", params={"q": "nadia"}, headers=h).json()["items"]
    assert listed[0]["creating"] and listed[0]["org_unit_id"] == str(unit_id)
    assert listed[0]["archive_policies"] == [str(policy_id)]
    # Cannot change it until it exists.
    url = f"/api/mailboxes/{created['id']}/password"
    assert api.post(url, json={"password": "Sec-Pass-2026"}, headers=h).status_code == 409

    # A full inventory before the agent created it does not delete it.
    agent.post(
        "/inventory",
        {
            "complete": True,
            "accounts": [
                {"carbonio_id": f"{k}-{tag}", "email": e, "status": "active"}
                for k, e in emails.items()
            ],
        },
    )
    actions = agent.post("/mail-stats", {"hours": []}).json()["actions"]
    mine = next(a for a in actions if a["id"] == created["action_id"])
    assert mine["action"] == "create" and mine["email"] == new_email
    assert mine["password"] == "Init-Pass-2026" and mine["must_change"] is True
    attrs = mine["create"]["attrs"]
    assert attrs["givenName"] == "Nadia" and attrs["displayName"] == "Nadia Benali"
    assert attrs["zimbraMailQuota"] == str(1 << 30) and attrs["zimbraPrefLocale"] == "fr"
    assert attrs["telephoneNumber"] == "021 00 00" and mine["create"]["cos"] == "default"
    agent.post(f"/account-actions/{created['action_id']}/done", {"error": None, "note": "zid-n"})
    # The next inventory finds it by its id: the same row, still in its structure.
    agent.post(
        "/inventory",
        {"accounts": [{"carbonio_id": "zid-n", "email": new_email, "status": "active"}]},
    )
    with Session(engine) as s:
        rows = s.scalars(select(Account).where(Account.email == new_email)).all()
        assert len(rows) == 1 and rows[0].carbonio_id == "zid-n"
        assert rows[0].org_unit_id == unit_id and rows[0].status is AccountStatus.ACTIVE
        action = s.get(AccountAction, uuid.UUID(created["action_id"]))
        assert action is not None and action.status == "done" and action.secret is None
        details = s.scalars(select(AuditEvent.details).where(AuditEvent.target_id == new_email))
        assert all("Init-Pass" not in str(d) for d in details)

    # A creation Carbonio refuses leaves no account behind.
    r = api.post("/api/mailboxes", json={**form, "local_part": "refused"}, headers=h)
    failed = r.json()
    agent.post(f"/account-actions/{failed['action_id']}/done", {"error": "account.INVALID_ATTR"})
    with Session(engine) as s:
        row = s.get(Account, uuid.UUID(failed["id"]))
        assert row is not None and row.status is AccountStatus.DELETED
    reqs = api.get("/api/mailboxes/requests", headers=h).json()
    kinds = {(q["action"], q["email"], q["status"]) for q in reqs}
    assert ("create", f"refused@{domain}", "failed") in kinds
    assert ("create", new_email, "done") in kinds
    assert ("password", emails["ben"], "pending") in kinds
    assert all(q["email"] != emails["cy"] for q in reqs)

    # Archiving: out of the policy, then back in.
    url = f"/api/mailboxes/{ids['ana']}/archiving"
    r = api.post(url, json={"policy_id": str(policy_id), "include": False}, headers=h)
    assert r.json()["archive_policies"] == []
    r = api.post(url, json={"policy_id": str(policy_id), "include": True}, headers=h)
    assert r.json()["archive_policies"] == [str(policy_id)]
    url = f"/api/mailboxes/{ids['cy']}/archiving"
    r = api.post(url, json={"policy_id": str(policy_id), "include": False}, headers=h)
    assert r.status_code == 404
    with Session(engine) as s:
        policy = s.get(ArchivePolicy, policy_id)
        assert policy is not None and str(ids["ana"]) not in policy.exclude_account_ids

    # One mailbox (account page): in scope only.
    one = api.get(f"/api/mailboxes/{ids['ana']}", headers=h)
    assert one.status_code == 200 and one.json()["archive_policies"] == [str(policy_id)]
    assert api.get(f"/api/mailboxes/{ids['cy']}", headers=h).status_code == 404

    # Modification: in scope only, never an administrator; two changes make one request.
    with Session(engine) as s, s.begin():  # the full inventory above reset the flag
        boss = s.get(Account, ids["boss"])
        assert boss is not None
        boss.is_admin = True
    url = f"/api/mailboxes/{ids['ben']}"
    assert (
        api.patch(f"/api/mailboxes/{ids['cy']}", json={"title": "x"}, headers=h).status_code == 404
    )
    assert (
        api.patch(f"/api/mailboxes/{ids['boss']}", json={"title": "x"}, headers=h).status_code
        == 403
    )
    assert api.patch(url, json={"first_name": ""}, headers=h).status_code == 422
    other_unit = {"org_unit_id": str(other_id)}
    assert api.patch(url, json=other_unit, headers=h).status_code == 422
    r = api.patch(url, json={"title": "Chef de service", "phone": "021 11"}, headers=h)
    assert r.status_code == 200 and r.json()["queued"], r.text
    r2 = api.patch(url, json={"mobile": "0550", "org_unit_id": str(dr_id), "cos": "dr"}, headers=h)
    assert r2.json()["id"] == r.json()["id"]
    actions = agent.post("/mail-stats", {"hours": []}).json()["actions"]
    mod = next(a for a in actions if a["id"] == r.json()["id"])
    assert mod["modify"] == {
        "attrs": {"title": "Chef de service", "telephoneNumber": "021 11", "mobile": "0550"},
        "cos": "dr",
    }
    agent.post(f"/account-actions/{mod['id']}/done", {"error": None})
    one = api.get(url, headers=h).json()
    assert one["org_unit_id"] == str(dr_id) and one["cos"] == "dr"
    assert one["profile"] == {"title": "Chef de service", "phone": "021 11", "mobile": "0550"}

    # A super administrator sees every mailbox through the same page.
    admin = login(api, engine)
    listed = api.get("/api/mailboxes", params={"q": domain}, headers=admin).json()
    assert emails["cy"] in {m["email"] for m in listed["items"]}
