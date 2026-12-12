"""Signatures set on many mailboxes: template, preview, apply, agent round trip."""

from __future__ import annotations

import uuid

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine, select
from sqlalchemy.orm import Session

from carborewind_api.db.models import AccountAction, AuditEvent

from .test_mail_traffic import api  # noqa: F401 - fixture
from .test_migrations import enroll, login

pytestmark = pytest.mark.integration


def test_signature_template_preview_apply(api: TestClient, engine: Engine) -> None:  # noqa: F811
    h = login(api, engine)
    agent = enroll(api, h)
    tag = uuid.uuid4().hex[:6]
    ana, ben, spam = f"ana{tag}@lnhc.dz", f"ben{tag}@lnhc.dz", f"spam.{tag}@lnhc.dz"
    agent.post(
        "/inventory",
        {
            "accounts": [
                {
                    "carbonio_id": f"a-{tag}",
                    "email": ana,
                    "status": "active",
                    "display_name": "Ana Bel",
                    "profile": {"title": "Ingénieure", "phone": "021 11 22 33"},
                },
                {"carbonio_id": f"b-{tag}", "email": ben, "status": "active"},
                {"carbonio_id": f"s-{tag}", "email": spam, "status": "active"},
            ]
        },
    )
    view = api.get("/api/signatures", headers=h).json()
    assert view["last"] is None and len(view["templates"]) == 1  # the default one
    assert view["templates"][0]["max_length"] == 10240
    assert {"key": "title", "label": "Fonction"} in view["fields"]
    assert {"key": "structure_fax", "label": "Fax de la structure"} in view["fields"]

    template = {
        "name": "Signature LNHC",
        "html": "<p onclick='x'><b>{{display_name}}</b>{{#title}}<br>{{title}}{{/title}}"
        "{{#phone}}<br>Tél. : {{phone}}{{/phone}}<script>1</script></p>",
        "set_new": True,
        "set_reply": False,
        "keep_personal": True,
        "max_length": 10240,
    }
    new = "/api/signatures/templates"
    bad = api.post(new, json={**template, "html": "{{poste}}"}, headers=h)
    assert bad.status_code == 422 and "{{poste}}" in bad.json()["detail"]
    bad = api.post(new, json={**template, "logo": "javascript:alert(1)"}, headers=h)
    assert bad.status_code == 422
    saved = api.post(new, json=template, headers=h).json()
    assert "<script>" in saved["removed"] and "onclick" not in saved["html"]
    tid = saved["id"]
    assert api.post(new, json=template, headers=h).status_code == 409  # same name
    short = api.post(
        new, json={**template, "name": "Courte", "html": "<p>{{first_name}}</p>"}, headers=h
    ).json()
    view = api.get("/api/signatures", headers=h).json()
    assert [t["name"] for t in view["templates"]] == [
        "Signature officielle",
        "Signature LNHC",
        "Courte",
    ]
    assert api.delete(f"{new}/{view['templates'][0]['id']}", headers=h).status_code == 204

    target = {"mode": "emails", "emails": [ana, ben, spam, f"nobody{tag}@lnhc.dz"]}
    pv = api.post(
        "/api/signatures/preview",
        json={"template": template, "target": target, "email": ben},
        headers=h,
    ).json()
    assert pv["count"] == 2  # the system mailbox is left out
    assert pv["unknown"] == [f"nobody{tag}@lnhc.dz"]
    assert [s["email"] for s in pv["samples"]] == [ben, ana]
    assert pv["samples"][1]["html"] == (
        "<p><b>Ana Bel</b><br>Ingénieure<br>Tél. : 021 11 22 33</p>"
    )
    assert pv["samples"][1]["text"] == "Ana Bel\nIngénieure\nTél. : 021 11 22 33"
    assert pv["samples"][0]["text"] == f"ben{tag}"

    go = {"template_id": tid, "target": target}
    stale = api.post("/api/signatures/apply", json={**go, "expected": 5}, headers=h)
    assert stale.status_code == 409
    r = api.post("/api/signatures/apply", json={**go, "expected": 2}, headers=h)
    assert r.status_code == 202 and r.json()["queued"] == 2

    actions = agent.post("/mail-stats", {"hours": []}).json()["actions"]
    mine = {a["email"]: a for a in actions if a["action"] == "signature"}
    assert set(mine) == {ana, ben}
    sig = mine[ana]["signature"]
    assert sig["op"] == "set" and sig["name"] == "Signature LNHC"
    assert sig["new"] is True and sig["reply"] is False and sig["keep_personal"] is True
    assert "batch" not in sig and "Ingénieure" in sig["html"]
    assert sig["managed"] == ["Courte", "Signature LNHC"]

    assert (
        agent.post(f"/account-actions/{mine[ana]['id']}/done", {"note": "kept personal default"})
    ).status_code == 204
    agent.post(f"/account-actions/{mine[ben]['id']}/done", {"error": "account.TOO_LONG"})
    last = api.get("/api/signatures", headers=h).json()["last"]
    assert last["total"] == 2 and last["done"] == 1 and last["failed"] == 1
    assert last["kept"] == 1 and last["pending"] == 0
    assert last["errors"] == [{"email": ben, "error": "account.TOO_LONG"}]
    with Session(engine) as s:
        row = s.get(AccountAction, uuid.UUID(mine[ana]["id"]))
        assert row is not None and row.payload is not None
        assert "html" not in row.payload and row.payload["note"] == "kept personal default"
        assert s.scalar(select(AuditEvent).where(AuditEvent.action == "signature.set"))

    # A second run replaces what still waits; a too long signature is refused at once.
    api.put(
        f"{new}/{tid}",
        json={**template, "html": "<p>" + "x" * 150 + "</p>", "max_length": 100},
        headers=h,
    )
    # The short one, applied meanwhile, does not cancel the other signature waiting.
    one = {"mode": "emails", "emails": [ana]}
    api.post(
        "/api/signatures/apply",
        json={"template_id": short["id"], "target": one, "expected": 1},
        headers=h,
    )
    r = api.post(
        "/api/signatures/apply",
        json={"template_id": tid, "target": one, "expected": 1},
        headers=h,
    ).json()
    assert r == {"queued": 0, "too_long": 1, "batch": r["batch"]}
    rm = api.post(
        "/api/signatures/apply",
        json={
            "template_id": tid,
            "target": {"mode": "emails", "emails": [ana, ben]},
            "op": "remove",
            "expected": 2,
        },
        headers=h,
    )
    assert rm.status_code == 202
    actions = agent.post("/mail-stats", {"hours": []}).json()["actions"]
    sigs = [a for a in actions if a["action"] == "signature"]
    removes = [a for a in sigs if a["signature"]["op"] == "remove"]
    assert len(removes) == 2 and {a["signature"]["name"] for a in removes} == {"Signature LNHC"}
    assert [a["signature"]["name"] for a in sigs if a["signature"]["op"] == "set"] == ["Courte"]
    # Leave no active agent behind (other tests count the active agents).
    assert api.post(f"/api/agents/{agent.id}/revoke", headers=h).status_code == 200
