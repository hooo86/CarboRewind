"""Update of Carbonio over root SSH: scripts, the run against a fake server, the API."""

from __future__ import annotations

import asyncio
import os
import re
import subprocess
import uuid
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine, delete, select
from sqlalchemy.ext.asyncio import async_sessionmaker
from sqlalchemy.orm import Session

from carborewind_api import agent_update, carbonio_upgrade, standby
from carborewind_api.config import Settings
from carborewind_api.db.models import Agent, AppSetting, AuditEvent
from carborewind_api.db.session import make_engine
from carborewind_api.main import create_app
from carborewind_api.pki import init_ca

from .test_migrations import enroll, login

pytestmark = pytest.mark.integration
FINGERPRINT = "SHA256:abcdefghijklmnopqrstuvwxyz0123456789ABCDEFG"
ROOT_PW = "Root-Pass-7c1e"
MESH_PW = "Mesh-Secret-55aa"


def test_scripts_are_valid_bash(tmp_path: Path) -> None:
    for step in carbonio_upgrade.SCRIPT_STEPS:
        text = carbonio_upgrade.script(step, ["lnhc-branding"])
        path = tmp_path / f"{step}.sh"
        path.write_text(text)
        assert subprocess.run(["/bin/bash", "-n", str(path)], check=False).returncode == 0  # noqa: S603
        assert text.rstrip().endswith(f'echo "step {step}: done"')
    assert "force-confold" in carbonio_upgrade.script("upgrade")
    assert "master.cf" in carbonio_upgrade.script("postfix")


def test_custom_packages(tmp_path: Path) -> None:
    good = tmp_path / "lnhc-branding"
    good.mkdir()
    (good / "install.sh").write_text("echo ok\n")
    (good / "logo.png").write_bytes(b"png")
    (tmp_path / "no-installer").mkdir()
    (tmp_path / "Bad Name").mkdir()
    (tmp_path / "Bad Name" / "install.sh").write_text("x")
    found = carbonio_upgrade.custom_packages(tmp_path)
    assert [(n, [f.name for f in files]) for n, files in found] == [
        ("lnhc-branding", ["install.sh", "logo.png"])
    ]
    assert carbonio_upgrade.custom_packages(tmp_path / "missing") == []


class FakeServer:
    """Answers like an up-to-date Carbonio; records what the update does."""

    def __init__(self) -> None:
        self.ran: list[str] = []
        self.files: dict[str, bytes] = {}
        self.typed: list[str] = []
        self.fail_at: str | None = None
        self.version = "Carbonio Release 26.9.2"
        self.connections = 0
        self.passwords: list[str] = []
        self.users: list[str] = []

    def connect(self, ip: str, port: int, username: str, password: str, fp: str) -> FakeServer:
        assert fp == FINGERPRINT and password in (ROOT_PW, "")
        self.passwords.append(password)
        self.users.append(username)
        self.connections += 1
        return self

    def workdir(self) -> None:
        pass

    def close(self) -> None:
        pass

    def mkdirs(self, path: str) -> None:
        pass

    def put(self, path: str, data: bytes, mode: int = 0o600) -> None:
        self.files[path.removeprefix(carbonio_upgrade.WORK + "/")] = data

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
        if command.startswith("bash "):
            step = os.path.basename(command.split()[-1]).removesuffix(".sh")
            self.ran.append(step)
            if on_line:
                on_line(f"{step} output, password {ROOT_PW}")
            if step == "upgrade":
                self.version = "Carbonio Release 26.12.0"
            return (1, "boom") if step == self.fail_at else (0, "")
        if command.startswith("systemd-run"):
            self.ran.append("reboot")
            return 0, ""
        if "zmcontrol -v" in command:
            return 0, self.version
        if "zmcontrol status" in command:
            return 0, "mailbox Running"
        if command == "hostname -f":
            return 0, "mail.lnhc.dz"
        if command.startswith("cat /var/lib/service-discover"):
            return 0, MESH_PW
        return 0, ""

    def run_pty(
        self,
        command: str,
        answer: str,
        *,
        prompt: re.Pattern[str],
        on_line: Callable[[str], None] | None = None,
        timeout: float = 0,
    ) -> tuple[int, str]:
        assert prompt.search("Insert the cluster credential password: ")
        self.typed.append(answer)
        if on_line:
            on_line(f"echo of {answer}")
        return 0, "There are no pending-setups to run"


@pytest.fixture
def env(
    migrated: str, tmp_path: Path, engine: Engine, monkeypatch: pytest.MonkeyPatch
) -> Iterator[dict[str, Any]]:
    init_ca(tmp_path / "pki")
    deb = tmp_path / "carborewind-agent_0.2_amd64.deb"
    deb.write_bytes(b"DEB")
    monkeypatch.setattr(
        agent_update, "published", lambda directory=None: {"path": deb, "version": "0.2"}
    )
    custom = tmp_path / "carbonio" / "lnhc-branding"
    custom.mkdir(parents=True)
    (custom / "install.sh").write_text("echo install\n")
    (custom / "login.png").write_bytes(b"PNG")
    monkeypatch.setattr(carbonio_upgrade, "CUSTOM_DIR", tmp_path / "carbonio")
    state = tmp_path / "state"
    state.mkdir()
    (state / "carbonio-ssh.key").write_text("PRIVATE")
    (state / "carbonio-ssh.key.pub").write_text("ssh-ed25519 AAAAC3Nza carborewind\n")
    settings = Settings(  # type: ignore[call-arg]
        environment="test",
        database_url=migrated,
        pki_dir=tmp_path / "pki",
        agent_proxy_ips=["testclient"],
        secret_key="u" * 40,
        server_state_dir=state,
    )
    keys = ["carbonio_upgrade", "carbonio_upgrade_secret", "standby"]
    with Session(engine) as s, s.begin():
        s.execute(delete(AppSetting).where(AppSetting.key.in_(keys)))
    with TestClient(create_app(settings), base_url="https://testserver") as client:
        yield {"api": client, "settings": settings}
    with Session(engine) as s, s.begin():
        s.execute(delete(AppSetting).where(AppSetting.key.in_(keys)))


def _run(settings: Settings, server: FakeServer, url: str) -> None:
    async def go() -> None:
        engine = make_engine(url)
        factory = async_sessionmaker(engine, expire_on_commit=False)
        try:
            await asyncio.wait_for(
                carbonio_upgrade.run(factory, settings, connect=server.connect, wait=0), 30
            )
        finally:
            await engine.dispose()

    asyncio.run(go())


def test_update_from_the_interface(env: dict[str, Any], engine: Engine, migrated: str) -> None:
    api, settings = env["api"], env["settings"]
    h = login(api, engine)
    agent = enroll(api, h)
    with Session(engine) as s, s.begin():
        s.add(AppSetting(key="standby", value={"enabled": True, "interval_minutes": 15}))
    view = api.get("/api/carbonio-upgrade", headers=h).json()
    assert view["state"]["status"] == "idle" and view["custom"] == ["lnhc-branding"]
    assert view["agent_package"] == "0.2" and view["replication"] is True
    assert view["ssh_public_key"] == "ssh-ed25519 AAAAC3Nza carborewind"
    assert [s["id"] for s in view["steps"]][:3] == ["check", "replication", "backup"]

    body = {
        "ip": "192.168.8.40",
        "password": ROOT_PW,
        "fingerprint": FINGERPRINT,
        "agent_id": agent.id,
    }
    r = api.post("/api/carbonio-upgrade/start", json=body, headers=h)
    assert r.status_code == 422 and "snapshot" in r.json()["detail"]
    bad = api.post(
        "/api/carbonio-upgrade/start",
        json={**body, "ip": "x; reboot", "snapshot_taken": True},
        headers=h,
    )
    assert bad.status_code == 422
    r = api.post("/api/carbonio-upgrade/start", json={**body, "snapshot_taken": True}, headers=h)
    assert r.status_code == 202, r.text
    assert (
        api.post(
            "/api/carbonio-upgrade/start", json={**body, "snapshot_taken": True}, headers=h
        ).status_code
        == 409
    )

    # The agent reports during the run (heartbeat after the reboot).
    with Session(engine) as s, s.begin():
        from datetime import UTC, datetime, timedelta

        a = s.get(Agent, uuid.UUID(agent.id))
        assert a is not None
        a.last_heartbeat_at = datetime.now(UTC) + timedelta(minutes=5)
    server = FakeServer()
    server.fail_at = "postfix"
    _run(settings, server, migrated)
    state = api.get("/api/carbonio-upgrade", headers=h).json()["state"]
    assert state["status"] == "failed" and "Postfix" in state["error"]
    assert server.ran == ["backup", "stop", "upgrade", "postfix"]
    assert server.typed == [MESH_PW]
    assert state["replication_paused"] is True
    logs = "\n".join(line for st in state["steps"].values() for line in st["log"])
    assert ROOT_PW not in logs and MESH_PW not in logs and "********" in logs

    # Resume: the finished steps are skipped.
    r = api.post("/api/carbonio-upgrade/resume", json={"password": ROOT_PW}, headers=h)
    assert r.status_code == 202
    server.fail_at = None
    server.ran.clear()
    _run(settings, server, migrated)
    state = api.get("/api/carbonio-upgrade", headers=h).json()["state"]
    assert state["status"] == "done", state.get("error")
    assert server.ran == ["postfix", "agent", "custom", "reboot", "verify"]
    assert server.files["agent.deb"] == b"DEB"
    assert server.files["custom/lnhc-branding/login.png"] == b"PNG"
    assert "lnhc-branding" in server.files["custom.sh"].decode()
    assert state["version_before"] == "Carbonio Release 26.9.2"
    assert state["version_after"] == "Carbonio Release 26.12.0"
    assert all(st["status"] == "done" for st in state["steps"].values())
    assert state["replication_paused"] is False
    with Session(engine) as s:
        cfg = asyncio.run(_standby_enabled(migrated))
        assert cfg is True
        actions = set(
            s.scalars(select(AuditEvent.action).where(AuditEvent.action.like("carbonio_upgrade.%")))
        )
        assert {"carbonio_upgrade.start", "carbonio_upgrade.resume"} <= actions
        secrets_left = s.get(AppSetting, "carbonio_upgrade_secret")
        assert secrets_left is None
    assert api.post("/api/carbonio-upgrade/finish", headers=h).json()["state"] == {"status": "idle"}


async def _standby_enabled(url: str) -> bool:
    engine = make_engine(url)
    try:
        async with async_sessionmaker(engine)() as db:
            return (await standby.load(db)).enabled
    finally:
        await engine.dispose()


def test_update_with_the_ssh_key_of_carborewind(
    env: dict[str, Any], engine: Engine, migrated: str
) -> None:
    """root logins by password refused (PermitRootLogin without-password): no password."""
    api, settings = env["api"], env["settings"]
    h = login(api, engine)
    body = {
        "ip": "192.168.8.40",
        "fingerprint": FINGERPRINT,
        "snapshot_taken": True,
        "reboot": False,
        "custom": False,
    }
    assert api.post("/api/carbonio-upgrade/start", json=body, headers=h).status_code == 202
    server = FakeServer()
    _run(settings, server, migrated)
    state = api.get("/api/carbonio-upgrade", headers=h).json()["state"]
    assert state["status"] == "done", state.get("error")
    assert set(server.passwords) == {""}
    assert "reboot" not in server.ran
    api.post("/api/carbonio-upgrade/finish", headers=h)
    (settings.server_state_dir / "carbonio-ssh.key").unlink()
    r = api.post("/api/carbonio-upgrade/start", json=body, headers=h)
    assert r.status_code == 422 and "SSH key" in r.json()["detail"]


def test_update_with_a_sudo_account(env: dict[str, Any], engine: Engine, migrated: str) -> None:
    """hb86 + its password: every command goes through sudo, root SSH stays closed."""
    api, settings = env["api"], env["settings"]
    h = login(api, engine)
    body = {
        "ip": "192.168.8.40",
        "username": "hb86",
        "fingerprint": FINGERPRINT,
        "snapshot_taken": True,
        "reboot": False,
        "custom": False,
    }
    r = api.post("/api/carbonio-upgrade/start", json=body, headers=h)
    assert r.status_code == 422 and "sudo" in r.json()["detail"]  # no password
    bad = api.post(
        "/api/carbonio-upgrade/start",
        json={**body, "username": "hb86; reboot", "password": ROOT_PW},
        headers=h,
    )
    assert bad.status_code == 422
    r = api.post("/api/carbonio-upgrade/start", json={**body, "password": ROOT_PW}, headers=h)
    assert r.status_code == 202 and r.json()["state"]["target"]["username"] == "hb86"
    server = FakeServer()
    _run(settings, server, migrated)
    state = api.get("/api/carbonio-upgrade", headers=h).json()["state"]
    assert state["status"] == "done", state.get("error")
    assert set(server.users) == {"hb86"} and set(server.passwords) == {ROOT_PW}
    api.post("/api/carbonio-upgrade/finish", headers=h)


class FakeChannel:
    def __init__(self, chunks: list[bytes]) -> None:
        self.chunks = chunks
        self.command = ""
        self.sent: list[bytes] = []

    def get_pty(self, **_: Any) -> None:
        pass

    def exec_command(self, command: str) -> None:
        self.command = command

    def sendall(self, data: bytes) -> None:
        self.sent.append(data)

    def recv_ready(self) -> bool:
        return bool(self.chunks)

    def recv(self, _: int) -> bytes:
        return self.chunks.pop(0)

    def exit_status_ready(self) -> bool:
        return not self.chunks

    def recv_exit_status(self) -> int:
        return 0

    def close(self) -> None:
        pass


class FakeTransport:
    def __init__(self, channel: FakeChannel) -> None:
        self.channel = channel

    def open_session(self) -> FakeChannel:
        return self.channel


class FakeClient:
    def __init__(self, channel: FakeChannel) -> None:
        self.transport = FakeTransport(channel)

    def get_transport(self) -> FakeTransport:
        return self.transport


def _remote(username: str, channel: FakeChannel) -> carbonio_upgrade.UpgradeRemote:
    remote = object.__new__(carbonio_upgrade.UpgradeRemote)
    remote.username = username
    remote._password = ROOT_PW
    remote.client = FakeClient(channel)  # type: ignore[assignment]
    return remote


def test_pending_setups_in_a_terminal() -> None:
    prompt = re.compile(r"(password|passphrase|secret|key)[^\n]*[:?]\s*$", re.I)
    chunks = [b"Running carbonio-mesh setup\r\n", b"Insert the cluster credential password: "]
    chunks += [b"\r\nThere are no pending-setups to run\r\n"]
    seen: list[str] = []
    channel = FakeChannel(list(chunks))
    code, out = _remote("hb86", channel).run_pty(
        "pending-setups -a", MESH_PW, prompt=prompt, on_line=seen.append
    )
    assert code == 0 and "no pending-setups" in out
    assert channel.command == "sudo -k -S -p '' pending-setups -a"
    # The sudo password first, then the cluster password at the prompt; none on a command line.
    assert channel.sent == [f"{ROOT_PW}\n".encode(), f"{MESH_PW}\n".encode()]
    assert MESH_PW not in channel.command and ROOT_PW not in channel.command
    assert any(line.endswith("********") for line in seen)
    channel = FakeChannel(list(chunks))
    _remote("root", channel).run_pty("pending-setups -a", MESH_PW, prompt=prompt)
    assert channel.command == "pending-setups -a"
    assert channel.sent == [f"{MESH_PW}\n".encode()]
