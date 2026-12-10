"""Firewall list: manual blocks, whitelist, pfBlockerNG feed with its token."""

from __future__ import annotations

import ipaddress
import uuid
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine, delete, update
from sqlalchemy.orm import Session

from carborewind_api import firewall
from carborewind_api.config import Settings
from carborewind_api.db.models import (
    Agent,
    AgentStatus,
    AppSetting,
    AuditEvent,
    FirewallBlock,
    LoginFailure,
    Role,
)
from carborewind_api.main import create_app
from carborewind_api.pki import init_ca

from .test_migrations import enroll, login

pytestmark = pytest.mark.integration


def test_subtract() -> None:
    nets = firewall.networks
    out = firewall.subtract(nets(["10.0.0.0/30", "1.2.3.4", "2001:db8::/48"]), nets(["10.0.0.1"]))
    assert [str(n) for n in out] == [
        "1.2.3.4/32",
        "10.0.0.0/32",
        "10.0.0.2/31",
        "2001:db8::/48",
    ]
    assert firewall.subtract(nets(["10.0.0.5"]), nets(["10.0.0.0/24"])) == []
    with pytest.raises(firewall.FirewallError):
        firewall.parse_network("10.0.0.0/4")
    with pytest.raises(firewall.FirewallError):
        firewall.parse_network("not-an-ip")
    assert firewall.label(ipaddress.ip_network("8.8.8.8/32")) == "8.8.8.8"


@pytest.fixture
def api(migrated: str, tmp_path: Path, engine: Engine) -> Iterator[TestClient]:
    init_ca(tmp_path / "pki")
    settings = Settings(  # type: ignore[call-arg]
        environment="test",
        database_url=migrated,
        pki_dir=tmp_path / "pki",
        agent_proxy_ips=["testclient"],
        secret_key="f" * 40,
    )
    with Session(engine) as s, s.begin():
        s.execute(delete(FirewallBlock))
        s.execute(delete(LoginFailure))
        s.execute(delete(AppSetting).where(AppSetting.key == firewall.KEY))
    with TestClient(create_app(settings), base_url="https://testserver") as client:
        yield client
    with Session(engine) as s, s.begin():  # leave no extra agent behind
        s.execute(
            update(Agent)
            .where(Agent.status == AgentStatus.ACTIVE)
            .values(status=AgentStatus.REVOKED)
        )


def test_blocks_whitelist_and_feed(api: TestClient, engine: Engine) -> None:
    h = login(api, engine)
    agent = enroll(api, h)
    with Session(engine) as s, s.begin():
        s.execute(
            update(Agent)
            .where(Agent.id == uuid.UUID(agent.id))
            .values(
                storage={
                    "mail": {"login_filter": {"safe_ips": ["203.0.113.10", "198.51.100.0/24"]}}
                }
            )
        )
        hour = datetime.now(UTC).replace(minute=0, second=0, microsecond=0)
        for ip, suspended in (("192.0.2.77", 0), ("8.8.4.4", 2), ("192.168.3.15", 3)):
            s.add(LoginFailure(hour=hour, ip=ip, failed_mailbox=9, suspended=suspended))
        old = hour - timedelta(days=20)
        s.add(LoginFailure(hour=old, ip="9.9.9.9", failed_mailbox=1, suspended=1))
    # Manual blocks; a whitelisted address is refused, a network is split around it.
    r = api.post("/api/firewall/blocks", json={"ip": "45.1.2.3", "reason": "scan"}, headers=h)
    assert r.status_code == 201 and r.json()["network"] == "45.1.2.3"
    r = api.post("/api/firewall/blocks", json={"ip": "203.0.113.10"}, headers=h)
    assert r.status_code == 422 and "whitelist" in r.json()["detail"]
    r = api.post("/api/firewall/blocks", json={"ip": "198.51.100.7/24"}, headers=h)
    assert r.status_code == 422
    assert api.post("/api/firewall/blocks", json={"ip": "1.0.0.0/2"}, headers=h).status_code == 422
    # No duration any more: every block stays until removed by hand.
    r = api.post("/api/firewall/blocks", json={"ip": "203.0.113.8/30", "days": 7}, headers=h)
    assert r.status_code == 422
    r = api.post("/api/firewall/blocks", json={"ip": "203.0.113.8/30"}, headers=h)
    assert r.status_code == 201 and r.json()["expires_at"] is None
    api.post("/api/firewall/blocks", json={"ip": "2001:db8::1"}, headers=h)
    # The login security list shows which addresses are in the firewall list.
    api.post("/api/firewall/blocks", json={"ip": "192.0.2.77"}, headers=h)
    sec = api.get("/api/mail/security", headers=h).json()
    assert {i["ip"]: i["firewall"] for i in sec["ips"]}["192.0.2.77"] is True

    # No token yet: the feed does not exist.
    assert api.get("/api/feeds/firewall/x/ipv4.txt").status_code == 404
    token = api.post("/api/firewall/token", headers=h).json()["token"]
    assert len(token) >= 40
    with Session(engine) as s:
        stored = s.get(AppSetting, firewall.KEY)
        assert stored is not None and token not in str(stored.value)
    r = api.get(f"/api/feeds/firewall/{token}/ipv4.txt")
    assert r.status_code == 200 and r.headers["content-type"].startswith("text/plain")
    lines = [x for x in r.text.splitlines() if not x.startswith("#")]
    # 203.0.113.8/30 minus 203.0.113.10; 8.8.4.4 suspended (public), now a permanent block;
    # 192.168.3.15 is private, 9.9.9.9 too old.
    assert lines == [
        "8.8.4.4",
        "45.1.2.3",
        "192.0.2.77",
        "203.0.113.8/31",
        "203.0.113.11",
    ]
    v6 = api.get(f"/api/feeds/firewall/{token}/ipv6.txt").text
    assert "2001:db8::1" in v6 and "45.1.2.3" not in v6
    assert api.get(f"/api/feeds/firewall/{token}x/ipv4.txt").status_code == 404
    assert api.get(f"/api/feeds/firewall/{token}/other.txt").status_code == 422

    # Settings: no automatic entries, an exclusion, only the firewall may download.
    r = api.put(
        "/api/firewall/settings",
        json={
            "include_suspended": False,
            "exclude": ["45.1.2.0/24"],
            "allowed_sources": ["192.168.3.254"],
        },
        headers=h,
    )
    assert r.status_code == 200 and r.json()["token_set"] is True
    assert api.get(f"/api/feeds/firewall/{token}/ipv4.txt").status_code == 404  # wrong source
    api.put(
        "/api/firewall/settings",
        json={"include_suspended": False, "exclude": ["45.1.2.0/24"], "allowed_sources": []},
        headers=h,
    )
    lines = api.get(f"/api/feeds/firewall/{token}/ipv4.txt").text.splitlines()
    # The suspended address was turned into a permanent block: it stays.
    assert "8.8.4.4" in lines and "45.1.2.3" not in lines
    overview = api.get("/api/firewall", headers=h).json()
    auto = {b["network"]: b for b in overview["blocks"]}["8.8.4.4"]
    assert auto["created_by"] == firewall.AUTO_NAME and auto["expires_at"] is None
    assert overview["counts"]["automatic"] == 1
    assert overview["settings"]["last_fetch"]["family"] == "ipv4"
    assert {b["network"]: b["whitelisted"] for b in overview["blocks"]}["45.1.2.3"] is True
    assert "203.0.113.10" in overview["whitelist"]
    assert overview["counts"]["ipv6"] == 1

    # Remove (also an address Carbonio had suspended: it does not come back), revoke.
    gone = {"ip": "45.1.2.3"}
    assert api.post("/api/firewall/blocks/remove", json=gone, headers=h).status_code == 204
    assert api.post("/api/firewall/blocks/remove", json=gone, headers=h).status_code == 404
    api.post("/api/firewall/blocks/remove", json={"ip": "8.8.4.4"}, headers=h)
    lines = api.get(f"/api/feeds/firewall/{token}/all.txt").text.splitlines()
    assert "8.8.4.4" not in lines and "203.0.113.11" in lines and "2001:db8::1" in lines
    assert api.delete("/api/firewall/token", headers=h).status_code == 204
    assert api.get(f"/api/feeds/firewall/{token}/ipv4.txt").status_code == 404
    with Session(engine) as s:
        actions = set(s.scalars(AuditEvent.__table__.select().with_only_columns(AuditEvent.action)))
        assert {"firewall.block", "firewall.unblock", "firewall.token"} <= actions

    viewer = login(api, engine, Role.VIEWER)
    assert api.get("/api/firewall", headers=viewer).status_code == 403
