"""HTTPS certificate of the server: hourly supervision, notifications, API, metric."""

from __future__ import annotations

import asyncio
import json
from collections.abc import Iterator
from datetime import UTC, datetime
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine, delete, select, update
from sqlalchemy.ext.asyncio import async_sessionmaker
from sqlalchemy.orm import Session

from carborewind_api import server_cert
from carborewind_api.config import Settings
from carborewind_api.db.models import Agent, AppSetting, Notification
from carborewind_api.db.session import make_engine
from carborewind_api.main import create_app
from carborewind_api.notifications import SmtpConfig
from carborewind_api.pki import init_ca

from ..test_server_cert import tls_server  # noqa: F401  (fixture)
from .test_migrations import enroll, login

pytestmark = pytest.mark.integration


def settings_for(url: str, tmp_path: Path, port: int, mode: str = "cloudflare") -> Settings:
    return Settings(  # type: ignore[call-arg]
        environment="test",
        database_url=url,
        pki_dir=tmp_path / "pki",
        agent_proxy_ips=["testclient"],
        secret_key="m" * 40,
        metrics_token="prom-token",
        tls_mode=mode,
        tls_probe_host="127.0.0.1",
        tls_probe_port=port,
        SERVER_NAME="carborewind.test",
        acme_dir=tmp_path / "acme",
    )


def supervise(url: str, settings: Settings) -> dict[str, object]:
    async def go() -> dict[str, object]:
        engine = make_engine(url)
        try:
            async with async_sessionmaker(engine)() as db, db.begin():
                return await server_cert.supervise(db, datetime.now(UTC), settings)
        finally:
            await engine.dispose()

    return asyncio.run(go())


@pytest.fixture
def clean(engine: Engine) -> Iterator[None]:
    with Session(engine) as s, s.begin():
        s.execute(delete(Notification))
        s.execute(delete(AppSetting))
        s.add(
            AppSetting(
                key="smtp",
                value=SmtpConfig(
                    enabled=True, host="smtp.test", sender="cr@example.com", recipients=["o@x.io"]
                ).to_json(),
            )
        )
    yield


def events(engine: Engine, name: str) -> list[Notification]:
    with Session(engine) as s:
        return list(
            s.scalars(
                select(Notification).where(
                    Notification.event == name, Notification.channel == "email"
                )
            )
        )


def test_supervision_alerts_and_renewal_outcomes(
    migrated: str,
    engine: Engine,
    tmp_path: Path,
    tls_server: tuple[int, Path],  # noqa: F811
    clean: None,
) -> None:
    port, _ = tls_server
    settings = settings_for(migrated, tmp_path, port)
    acme = tmp_path / "acme"
    (acme / "requests").mkdir(parents=True)

    def attempt(ident: str, ok: bool, renewed: bool = False) -> None:
        (acme / "status.json").write_text(
            json.dumps(
                {
                    "mode": "cloudflare",
                    "last_attempt": {
                        "id": ident,
                        "ok": ok,
                        "renewed": renewed,
                        "error": None if ok else "certbot exited with 1",
                        "output": None if ok else "Cloudflare: Invalid API token",
                    },
                }
            )
        )

    # 10 days left: below the 21 days of Let's Encrypt, alert once a day.
    view = supervise(migrated, settings)
    assert view["severity"] == "warning"
    supervise(migrated, settings)
    [alert] = events(engine, "server_certificate_expiring")
    assert "carborewind.test" in alert.subject and "Cloudflare" in alert.body
    attempt("a" * 32, ok=False)
    supervise(migrated, settings)
    supervise(migrated, settings)  # same attempt: one message
    [failed] = events(engine, "server_certificate_renew_failed")
    assert "Invalid API token" in failed.body
    attempt("b" * 32, ok=True, renewed=True)
    supervise(migrated, settings)
    assert len(events(engine, "server_certificate_renewed")) == 1
    attempt("c" * 32, ok=True)  # nothing to renew: no message
    supervise(migrated, settings)
    assert len(events(engine, "server_certificate_renewed")) == 1

    init_ca(tmp_path / "pki")
    with TestClient(create_app(settings), base_url="https://testserver") as api:
        h = login(api, engine)
        shown = api.get("/api/monitoring/server-certificate", headers=h).json()
        assert shown["carbonio"] == [] and shown["carbonio_severity"] == "ok"
        assert shown["certificates"][0]["certificate"]["names"] == ["carborewind.test"]
        assert shown["acme"]["last_attempt"]["id"] == "c" * 32
        r = api.post("/api/monitoring/server-certificate/renew", json={"force": True}, headers=h)
        assert r.status_code == 202, r.text
        asked = json.loads((acme / "requests" / "renew.json").read_text())
        assert asked["force"] is True and asked["by"]
        again = api.post("/api/monitoring/server-certificate/renew", json={}, headers=h)
        assert again.status_code == 409
        metrics = api.get("/metrics", headers={"Authorization": "Bearer prom-token"}).text
        assert "carborewind_server_certificate_expiry_seconds " in metrics

    (acme / "requests" / "renew.json").unlink()
    local = settings_for(migrated, tmp_path, port, mode="local_ca")
    with TestClient(create_app(local), base_url="https://testserver") as api:
        h = login(api, engine)
        r = api.post("/api/monitoring/server-certificate/renew", json={}, headers=h)
        assert r.status_code == 202, r.text  # the local CA certificate is renewable too
        # The Let's Encrypt outcome of the previous mode is not shown for this certificate.
        assert (
            api.get("/api/monitoring/server-certificate", headers=h).json()["acme"]["last_attempt"]
            is None
        )
    custom = settings_for(migrated, tmp_path, port, mode="custom")
    with TestClient(create_app(custom), base_url="https://testserver") as api:
        h = login(api, engine)
        r = api.post("/api/monitoring/server-certificate/renew", json={}, headers=h)
        assert r.status_code == 409


def test_agents_must_trust_lets_encrypt_first(
    migrated: str, engine: Engine, tmp_path: Path, clean: None
) -> None:
    init_ca(tmp_path / "pki")
    settings = settings_for(migrated, tmp_path, 1)
    with TestClient(create_app(settings), base_url="https://testserver") as api:
        agent = enroll(api, login(api, engine))

    async def late() -> list[tuple[str, str | None]]:
        engine_ = make_engine(migrated)
        try:
            async with async_sessionmaker(engine_)() as db:
                return await server_cert.agents_not_ready(db)
        finally:
            await engine_.dispose()

    with Session(engine) as s, s.begin():
        s.execute(update(Agent).where(Agent.id == agent.id).values(version="1.0.0+202612131030.a"))
        name = s.get(Agent, agent.id).name  # type: ignore[union-attr]
    assert name in [n for n, _ in asyncio.run(late())]
    with Session(engine) as s, s.begin():
        s.execute(update(Agent).where(Agent.id == agent.id).values(version="1.1.0+202612140900.b"))
    assert name not in [n for n, _ in asyncio.run(late())]
    with Session(engine) as s, s.begin():  # other tests list the agents
        s.execute(delete(Agent).where(Agent.id == agent.id))
