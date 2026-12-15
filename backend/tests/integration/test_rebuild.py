"""Rebuild of the Carbonio server on a new VM (menu Reconstruction), with a fake VM."""

from __future__ import annotations

import asyncio
import base64
import os
import subprocess
import uuid
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine, delete, select, update
from sqlalchemy.ext.asyncio import async_sessionmaker
from sqlalchemy.orm import Session

from carborewind_api import rebuild
from carborewind_api.config import Settings
from carborewind_api.db.models import Account, Agent, AgentStatus, AppSetting, AuditEvent, Role
from carborewind_api.db.session import make_engine
from carborewind_api.main import create_app
from carborewind_api.pki import init_ca

from .test_migrations import enroll, login
from .test_storage_settings import NAS, NAS2

pytestmark = pytest.mark.integration
KEY = base64.b64encode(b"k" * 32).decode()
FINGERPRINT = "SHA256:abcdefghijklmnopqrstuvwxyz0123456789ABCDEFG"


# ------------------------------------------------------------------ pure parts


def test_validation_and_scripts(tmp_path: Path) -> None:
    assert rebuild.check_hostname("Mail.LNHC.dz.") == "mail.lnhc.dz"
    for bad in ("mail", "lnhc.dz", "mail;rm -rf /.lnhc.dz", "-x.lnhc.dz"):
        with pytest.raises(rebuild.RebuildError):
            rebuild.check_hostname(bad)
    with pytest.raises(rebuild.RebuildError):
        rebuild.check_username("root; reboot")
    with pytest.raises(rebuild.RebuildError):
        rebuild.check_key("not-base64!")
    with pytest.raises(rebuild.RebuildError):
        rebuild.check_key(base64.b64encode(b"short").decode())
    assert rebuild.check_key(KEY + "\n") == KEY
    with pytest.raises(rebuild.RebuildError):
        rebuild.check_packages(["carbonio-mta", "x; reboot"])
    target = rebuild.Target("192.168.8.50", 22, "root", "mail.lnhc.dz", "192.168.8.41", "x")
    plan = rebuild.Plan(
        target=target,
        domains=["lnhc.dz", "lnhc-dz.com"],
        api_host="carborewind.lnhc.dz",
        api_url="https://carborewind.lnhc.dz",
        api_ca=b"CA",
        admin_name="carborewind@lnhc.dz",
        storage_request={"revision": 1},
        repository_key=KEY,
        enrol_token="Enrol-Token-9f8e7d",
    )
    for step in rebuild.REMOTE_STEPS:
        text, files = rebuild.script(step, plan)
        path = tmp_path / f"{step}.sh"
        path.write_text(text)
        syntax = subprocess.run(["/bin/bash", "-n", str(path)], check=False)  # noqa: S603
        assert syntax.returncode == 0, step
        assert text.rstrip().endswith(f'echo "step {step}: done"')
        # Secrets travel in files, never in the script (the command line of the VM).
        for secret in plan.secrets():
            assert secret not in text, (step, secret)
    _, files = rebuild.script("system", plan)
    assert files["hosts"][0].decode().splitlines()[1:3] == [
        "192.168.8.50 mail.lnhc.dz mail",
        "192.168.8.41 carborewind.lnhc.dz",
    ]
    _, files = rebuild.script("provision", plan)
    zmp = files["provision.zmp"][0].decode()
    assert "createDomain lnhc-dz.com" in zmp and "createDomain lnhc.dz\n" not in zmp


# ------------------------------------------------------------------ fake VM


class FakeVM:
    """Records what the rebuild does; every script succeeds unless told otherwise."""

    def __init__(self) -> None:
        self.markers: set[str] = set()
        self.files: dict[str, bytes] = {}
        self.ran: list[str] = []
        self.fail_at: str | None = None
        self.password_seen: list[str] = []

    def connect(self, ip: str, port: int, username: str, password: str, fp: str) -> FakeVM:
        assert fp == FINGERPRINT
        self.password_seen.append(password)
        return self

    def workdir(self) -> None:
        pass

    def close(self) -> None:
        pass

    def put(self, path: str, data: bytes, mode: int = 0o600) -> None:
        self.files[os.path.basename(path)] = data

    def put_file(self, path: str, source: Path) -> None:
        self.files[os.path.basename(path)] = source.read_bytes()

    def run(
        self,
        command: str,
        *,
        as_root: bool = True,
        on_line: Callable[[str], None] | None = None,
        timeout: float = 0,
    ) -> tuple[int, str]:
        if command.startswith("test -f "):
            step = os.path.basename(command.split()[-1]).removesuffix(".done")
            return (0 if step in self.markers else 1), ""
        if command.startswith("bash "):
            step = os.path.basename(command.split()[-1]).removesuffix(".sh")
            self.ran.append(step)
            if on_line:
                on_line(f"working on {step} with {self.password_seen[-1]}")
            if step == self.fail_at:
                return 1, "boom"
            self.markers.add(step)
            return 0, ""
        return 0, ""


@pytest.fixture
def env(
    migrated: str, tmp_path: Path, engine: Engine, monkeypatch: pytest.MonkeyPatch
) -> Iterator[dict[str, Any]]:
    init_ca(tmp_path / "pki")
    state = tmp_path / "state"
    (state / "tls").mkdir(parents=True)
    (state / "env").write_text("X=1\n")
    (state / "tls" / "local-ca.crt").write_text("LOCAL CA")
    debs = tmp_path / "agent-dist"
    debs.mkdir()
    (debs / "carborewind-agent_0.1_amd64.deb").write_bytes(b"DEB")
    monkeypatch.setattr(rebuild, "AGENT_DEB_DIR", debs)
    monkeypatch.setenv("SERVER_NAME", "carborewind.lnhc.dz")
    settings = Settings(  # type: ignore[call-arg]
        environment="test",
        database_url=migrated,
        pki_dir=tmp_path / "pki",
        agent_proxy_ips=["testclient"],
        secret_key="r" * 40,
        server_state_dir=state,
    )
    with Session(engine) as s, s.begin():
        s.execute(delete(AppSetting).where(AppSetting.key.in_(["rebuild", "rebuild_secret"])))
        s.execute(delete(AppSetting).where(AppSetting.key.in_(["storage", "standby"])))
    with TestClient(create_app(settings), base_url="https://testserver") as client:
        yield {"api": client, "settings": settings}
    with Session(engine) as s, s.begin():
        s.execute(
            update(Agent)
            .where(Agent.status == AgentStatus.ACTIVE)
            .values(status=AgentStatus.REVOKED)
        )
        s.execute(delete(AppSetting).where(AppSetting.key.in_(["storage", "standby"])))


def _run(settings: Settings, vm: FakeVM, url: str) -> None:
    """Run the rebuild; when the agent appears, enrol it (what the VM's agent would do)."""

    async def go() -> None:
        engine = make_engine(url)
        factory = async_sessionmaker(engine, expire_on_commit=False)
        task = asyncio.create_task(rebuild.run(factory, settings, connect=vm.connect, poll=0.05))
        deadline = asyncio.get_running_loop().time() + 30
        try:
            while not task.done():
                assert asyncio.get_running_loop().time() < deadline, "rebuild did not finish"
                await asyncio.sleep(0.05)
                async with factory() as db, db.begin():
                    state = await rebuild.load(db)
                    if state.get("agent_id"):
                        agent = await db.get(Agent, uuid.UUID(state["agent_id"]))
                        if agent is not None and agent.status is AgentStatus.PENDING:
                            agent.status = AgentStatus.ACTIVE
            await asyncio.wait_for(task, 10)
        finally:
            await engine.dispose()

    asyncio.run(go())


def test_rebuild_from_the_interface(
    env: dict[str, Any], engine: Engine, migrated: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    api, settings = env["api"], env["settings"]
    real_progress = rebuild.replay_progress

    async def progress(db: Any) -> dict[str, Any]:
        # The agent of the VM replays the mailboxes; here: done as soon as it is enrolled.
        out = await real_progress(db)
        return {**out, "remaining": 0, "pending_jobs": 0}

    monkeypatch.setattr(rebuild, "replay_progress", progress)
    h = login(api, engine)
    out = api.get("/api/rebuild", headers=h).json()
    assert out["state"]["status"] == "idle" and len(out["steps"]) == 13
    assert out["defaults"]["agent_package"] and out["defaults"]["api_host"] == "carborewind.lnhc.dz"
    body = {
        "ip": "192.168.8.50",
        "username": "root",
        "password": "Root-Pass-123",
        "hostname": "mail.lnhc.dz",
        "api_ip": "192.168.8.41",
        "fingerprint": FINGERPRINT,
        "repository_key": KEY,
    }
    # The backups must be on a NAS.
    r = api.post("/api/rebuild/start", json=body, headers=h)
    assert r.status_code == 409 and "NAS" in r.json()["detail"]
    api.put(
        "/api/settings/storage",
        json={"primary": {"kind": "smb", "smb": NAS, "migrate": True}, "copy_02": NAS2},
        headers=h,
    )
    assert api.post("/api/rebuild/start", json={**body, "ip": "x"}, headers=h).status_code == 422
    bad_key = {**body, "repository_key": "AAAA"}
    assert api.post("/api/rebuild/start", json=bad_key, headers=h).status_code == 422
    r = api.post("/api/rebuild/start", json=body, headers=h)
    assert r.status_code == 202 and r.json()["state"]["status"] == "queued"
    assert api.post("/api/rebuild/start", json=body, headers=h).status_code == 409
    with Session(engine) as s:
        stored = str(s.get(AppSetting, "rebuild_secret").value)  # type: ignore[union-attr]
        assert "Root-Pass-123" not in stored and KEY not in stored
        audits = " ".join(str(a.details) for a in s.scalars(select(AuditEvent)))
        assert "Root-Pass-123" not in audits and KEY not in audits

    # First attempt: the packages step fails.
    vm = FakeVM()
    vm.fail_at = "packages"
    _run(settings, vm, migrated)
    state = api.get("/api/rebuild", headers=h).json()["state"]
    assert state["status"] == "failed" and "Installation des paquets" in state["error"]
    assert state["steps"]["packages"]["status"] == "failed"
    log = "\n".join(state["steps"]["packages"]["log"])
    assert "Root-Pass-123" not in log and "********" in log  # the password is masked
    with Session(engine) as s:
        assert s.get(AppSetting, "rebuild_secret") is None  # taken, erased

    # Resume: finished steps are skipped, the rest runs, the mailboxes are replayed.
    vm.fail_at = None
    r = api.post("/api/rebuild/resume", json={"password": "Root-Pass-123"}, headers=h)
    assert r.status_code == 202
    # The key is needed again: the agent is not installed yet.
    _run(settings, vm, migrated)
    state = api.get("/api/rebuild", headers=h).json()["state"]
    assert state["status"] == "failed" and "repository key" in state["error"]
    api.post(
        "/api/rebuild/resume",
        json={"password": "Root-Pass-123", "repository_key": KEY},
        headers=h,
    )
    _run(settings, vm, migrated)
    state = api.get("/api/rebuild", headers=h).json()["state"]
    assert state["status"] == "ready", state.get("error")
    assert vm.ran.count("system") == 1 and vm.ran.count("packages") == 2
    assert vm.ran[-1] == "enroll"
    assert vm.files["agent.deb"] == b"DEB"
    assert vm.files["repository.key"].decode().strip() == KEY
    assert vm.files["api-ca.crt"] == b"LOCAL CA"
    request = vm.files["request.json"].decode()
    assert '"password": "p@ss"' in request  # the NAS, as the agent would apply it
    env_file = vm.files["agent.env"].decode()
    assert "CARBOREWIND_AGENT_API_URL=https://carborewind.lnhc.dz" in env_file
    assert "carborewind@lnhc.dz" in env_file
    with Session(engine) as s:
        agent = s.get(Agent, uuid.UUID(state["agent_id"]))
        assert agent is not None and agent.role == "standby"
        standby = s.get(AppSetting, "standby")
        assert standby is not None and standby.value["enabled"] is True

    assert api.post("/api/rebuild/finish", headers=h).json()["state"]["status"] == "idle"
    viewer = login(api, engine, Role.VIEWER)
    assert api.get("/api/rebuild", headers=viewer).status_code == 403


def test_check_shows_the_host_key(
    env: dict[str, Any], engine: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    api = env["api"]
    h = login(api, engine)
    seen: list[tuple[str, int, str, str]] = []

    def fake_probe(ip: str, port: int, user: str, password: str) -> dict[str, Any]:
        seen.append((ip, port, user, password))
        if password != "good":
            raise rebuild.RebuildError("SSH: user name or password refused")
        return {"fingerprint": FINGERPRINT, "problems": [], "system": "Ubuntu 22.04.4 LTS"}

    monkeypatch.setattr(rebuild, "probe", fake_probe)
    r = api.post("/api/rebuild/check", json={"ip": "192.168.8.50", "password": "bad"}, headers=h)
    assert r.status_code == 409 and "refused" in r.json()["detail"]
    r = api.post("/api/rebuild/check", json={"ip": "192.168.8.50", "password": "good"}, headers=h)
    assert r.status_code == 200 and r.json()["fingerprint"] == FINGERPRINT
    assert seen[-1] == ("192.168.8.50", 22, "root", "good")


def test_inventory_rebinds_a_recreated_account(env: dict[str, Any], engine: Engine) -> None:
    api = env["api"]
    h = login(api, engine)
    agent = enroll(api, h)
    tag = uuid.uuid4().hex[:6]
    email = f"zoe{tag}@rebuilt.test"
    agent.post(
        "/inventory",
        {"accounts": [{"carbonio_id": f"old-{tag}", "email": email, "status": "active"}]},
    )
    with Session(engine) as s:
        before = s.scalar(select(Account).where(Account.email == email))
        assert before is not None
    # The rebuilt Carbonio gave the account a new id: same mailbox, history kept.
    r = agent.post(
        "/inventory",
        {"accounts": [{"carbonio_id": f"new-{tag}", "email": email, "status": "active"}]},
    )
    assert r.status_code == 200, r.text
    with Session(engine) as s:
        rows = s.scalars(select(Account).where(Account.email == email)).all()
        assert [(a.id, a.carbonio_id) for a in rows] == [(before.id, f"new-{tag}")]
