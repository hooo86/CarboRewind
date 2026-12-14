"""Account lists (menu Listes): bulk add, filter, backup policy on a list, permissions."""

from __future__ import annotations

import uuid
from collections.abc import Callable
from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine, select, update
from sqlalchemy.orm import Session

from carborewind_api.db.models import Account, AccountStatus, Job, JobKind, JobStatus, Role

from .test_rbac_api import _as, app_client, domains  # noqa: F401 - fixtures
from .test_scheduler import run_tick

pytestmark = pytest.mark.integration


def test_lists(
    app_client: Callable[[], TestClient],  # noqa: F811
    engine: Engine,
    domains: tuple[uuid.UUID, uuid.UUID],  # noqa: F811
    migrated: str,
) -> None:
    mine, other = domains
    with Session(engine) as s, s.begin():
        accounts = {
            (a.domain_id, a.email.split("@")[0]): a
            for a in s.scalars(select(Account).where(Account.domain_id.in_([mine, other])))
        }
        alice, bob = accounts[(mine, "alice")], accounts[(mine, "bob")]
        far = accounts[(other, "alice")]
        s.execute(
            update(Account)
            .where(Account.id == bob.id)
            .values(aliases=[f"robert@{bob.email.split('@')[1]}"])
        )
        ids = {"alice": str(alice.id), "bob": str(bob.id), "far": str(far.id)}
        emails = {"alice": alice.email, "bob": bob.email, "far": far.email}
        mine_name = alice.email.split("@")[1]
        far_domain = far.email.split("@")[1]
        alice_id = alice.id

    admin, h, _ = _as(app_client, engine, [(Role.SUPER_ADMIN, None)])
    name = f"Direction {uuid.uuid4().hex[:6]}"
    r = admin.post("/api/lists", json={"name": name, "description": "Comité"}, headers=h)
    assert r.status_code == 201 and r.json()["count"] == 0
    list_id = r.json()["id"]
    assert admin.post("/api/lists", json={"name": name}, headers=h).status_code == 409

    # Bulk add: a selection, pasted addresses (an alias finds its account), a search.
    url = f"/api/lists/{list_id}/members"
    r = admin.post(url, json={"account_ids": [ids["alice"]]}, headers=h)
    assert r.json()["added"] == 1
    pasted = [f"robert@{mine_name}", emails["alice"].upper(), "nobody@nowhere.test"]
    r = admin.post(url, json={"emails": pasted}, headers=h).json()
    assert (r["added"], r["already"], r["unknown"], r["count"]) == (
        1,
        1,
        ["nobody@nowhere.test"],
        2,
    )
    r = admin.post(url, json={"q": "alice", "filters": [f"domain:eq:{far_domain}"]}, headers=h)
    assert r.json()["added"] == 1 and r.json()["count"] == 3  # the deleted account is left out

    # The list is a filter of the account list, and a column.
    r = admin.get(
        "/api/accounts", params={"f": f"list:in:{list_id}", "limit": 50}, headers=h
    ).json()
    assert {i["email"] for i in r["items"]} == set(emails.values())
    assert all(name in i["lists"] for i in r["items"])
    out = admin.get(
        "/api/accounts", params={"f": f"list:not_in:{list_id}", "limit": 200}, headers=h
    ).json()
    assert not {i["email"] for i in out["items"]} & set(emails.values())
    assert admin.get("/api/accounts", params={"f": "list:in:nope"}, headers=h).status_code == 422

    # A backup policy on the list backs up its members only, on its schedule.
    policy = admin.post(
        "/api/policies",
        json={
            "name": f"Sauvegarde {name}",
            "target_type": "list",
            "target_id": list_id,
            "backup_type": "incremental",
            "schedule": "0 1 * * *",
            "timezone": "UTC",
            "retention": {"last": 7},
        },
        headers=h,
    )
    assert policy.status_code == 201, policy.text
    assert policy.json()["target_name"] == name and policy.json()["account_count"] == 3
    lists = admin.get("/api/lists", headers=h).json()
    assert [p["name"] for p in next(x for x in lists if x["id"] == list_id)["policies"]] == [
        f"Sauvegarde {name}"
    ]
    with Session(engine) as s, s.begin():
        s.execute(
            update(Job)
            .where(Job.status.in_([JobStatus.QUEUED, JobStatus.RUNNING]))
            .values(status=JobStatus.CANCELLED)
        )
    run_tick(migrated, datetime.now(UTC) + timedelta(days=1), retention=False)
    with Session(engine) as s:
        queued = {
            str(j.account_id)
            for j in s.scalars(
                select(Job).where(
                    Job.kind == JobKind.BACKUP,
                    Job.status == JobStatus.QUEUED,
                    Job.policy_id == uuid.UUID(policy.json()["id"]),
                )
            )
        }
    assert queued == set(ids.values())
    assert admin.delete(f"/api/lists/{list_id}", headers=h).status_code == 409  # used

    # A domain administrator adds and removes only the accounts of their domain.
    dom, hd, _ = _as(app_client, engine, [(Role.DOMAIN_ADMIN, mine)])
    other_list = admin.post("/api/lists", json={"name": f"Autre {name}"}, headers=h).json()["id"]
    r = dom.post(
        f"/api/lists/{other_list}/members",
        json={"account_ids": [ids["alice"], ids["far"]]},
        headers=hd,
    ).json()
    assert (r["added"], r["refused"]) == (1, 1)
    admin.post(f"/api/lists/{other_list}/members", json={"account_ids": [ids["far"]]}, headers=h)
    r = dom.post(f"/api/lists/{other_list}/members/remove", json={"all": True}, headers=hd)
    assert r.json()["count"] == 1  # the other domain's account stays
    # Removing, deleting.
    r = admin.post(
        f"/api/lists/{other_list}/members/remove", json={"account_ids": [ids["far"]]}, headers=h
    )
    assert r.json()["count"] == 0
    assert admin.delete(f"/api/lists/{other_list}", headers=h).status_code == 204
    viewer, hv, _ = _as(app_client, engine, [(Role.VIEWER, mine)])
    assert viewer.get("/api/lists", headers=hv).status_code == 200
    assert viewer.post("/api/lists", json={"name": "x"}, headers=hv).status_code == 403
    with Session(engine) as s:
        assert s.get(Account, alice_id).status is AccountStatus.ACTIVE  # type: ignore[union-attr]


def test_policy_accounts_can_be_changed(
    app_client: Callable[[], TestClient],  # noqa: F811
    engine: Engine,
    domains: tuple[uuid.UUID, uuid.UUID],  # noqa: F811
) -> None:
    """The accounts a policy covers: listed with the pol filter, changed in place."""
    mine, other = domains
    with Session(engine) as s:
        rows = list(
            s.scalars(
                select(Account).where(
                    Account.domain_id.in_([mine, other]), Account.status != AccountStatus.DELETED
                )
            )
        )
        by_name = {(a.domain_id, a.email.split("@")[0]): a for a in rows}
        alice, bob = by_name[(mine, "alice")], by_name[(mine, "bob")]
        mine_emails = {a.email for a in rows if a.domain_id == mine}
        ids = {"alice": str(alice.id), "bob": str(bob.id)}
    admin, h, _ = _as(app_client, engine, [(Role.SUPER_ADMIN, None)])
    tag = uuid.uuid4().hex[:6]
    body = {
        "name": f"Domaine {tag}",
        "target_type": "domain",
        "target_id": str(mine),
        "backup_type": "incremental",
        "schedule": "0 1 * * *",
        "timezone": "UTC",
        "retention": {"last": 7},
        "enabled": False,
    }
    policy = admin.post("/api/policies", json=body, headers=h).json()
    url = f"/api/policies/{policy['id']}"

    def covered() -> set[str]:
        page = admin.get(
            "/api/accounts", params={"f": f"pol:in:{policy['id']}", "limit": 200}, headers=h
        ).json()
        return {i["email"] for i in page["items"]}

    assert covered() == mine_emails  # disabled, still listed
    # A selection of accounts instead of the domain.
    r = admin.patch(url, json={"target_type": "accounts", "account_ids": [ids["alice"]]}, headers=h)
    assert r.status_code == 200, r.text
    assert (r.json()["target_type"], r.json()["target_id"]) == ("accounts", None)
    assert covered() == {alice.email}
    r = admin.patch(url, json={"account_ids": [ids["alice"], ids["bob"]]}, headers=h)
    assert covered() == {alice.email, bob.email}
    # A list, then one account.
    list_id = admin.post("/api/lists", json={"name": f"Liste {tag}"}, headers=h).json()["id"]
    admin.post(f"/api/lists/{list_id}/members", json={"account_ids": [ids["bob"]]}, headers=h)
    r = admin.patch(url, json={"target_type": "list", "target_id": list_id}, headers=h)
    assert r.json()["target_name"] == f"Liste {tag}" and covered() == {bob.email}
    r = admin.patch(url, json={"target_type": "account", "target_id": ids["alice"]}, headers=h)
    assert r.json()["account_ids"] == [] and covered() == {alice.email}
    bad = admin.patch(url, json={"target_type": "accounts", "account_ids": []}, headers=h)
    assert bad.status_code == 422
    assert admin.patch(url, json={"target_type": "list"}, headers=h).status_code == 422
    assert admin.get("/api/accounts", params={"f": "pol:in:nope"}, headers=h).status_code == 422
    # A domain administrator cannot move their policy onto another domain.
    dom, hd, _ = _as(app_client, engine, [(Role.DOMAIN_ADMIN, mine)])
    r = dom.patch(url, json={"target_type": "domain", "target_id": str(other)}, headers=hd)
    assert r.status_code == 403
    r = dom.patch(url, json={"target_type": "domain", "target_id": str(mine)}, headers=hd)
    assert r.status_code == 200 and covered() == mine_emails
