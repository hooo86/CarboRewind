"""Update of Carbonio over root SSH: scripts, the run against a fake server, the API."""

from __future__ import annotations

import asyncio
import os
import re
import subprocess
import uuid
from collections.abc import Callable, Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine, delete, select
from sqlalchemy.ext.asyncio import async_sessionmaker
from sqlalchemy.orm import Session

from carborewind_api import agent_update, carbonio_upgrade, standby
from carborewind_api.config import Settings
from carborewind_api.db.models import (
    Account,
    AccountStatus,
    Agent,
    AppSetting,
    AuditEvent,
    Domain,
)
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
        self.mail_broken = False  # the outgoing mail bounces
        self.restored = False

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
            if step == "rollback":
                self.restored = True
            if step == "mailcheck":
                return 0, self._mail_log()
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

    def _mail_log(self) -> str:
        text = self.files["mailcheck.sh"].decode()
        tokens = re.search(r"for T in ([^;]*); do", text)
        assert tokens is not None
        out = []
        for token in tokens.group(1).split():
            amavis = "relay=127.0.0.1[127.0.0.1]:10032, status=sent (queued as B2)"
            out.append(f"{token} postfix/smtp[1]: A1: to=<x@y.dz>, {amavis}")
            if token.endswith("-out"):
                if self.mail_broken and not self.restored:
                    out.append(
                        f"{token} postfix/smtp[2]: B2: to=<v@gmail.com>, status=bounced (550)"
                    )
                else:
                    relay = "relay=gmail-smtp-in.l.google.com[142.250.1.27]:25"
                    out.append(
                        f"{token} postfix/smtp[2]: B2: to=<v@gmail.com>, {relay}, status=sent"
                    )
            else:
                out.append(f"{token} postfix/lmtp[3]: B2: to=<x@y.dz>, relay=mail, status=sent")
        return "\n".join(out)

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
    keys = ["carbonio_upgrade", "carbonio_upgrade_secret", "standby", "smtp"]
    sent: list[tuple[str, list[str], str | None]] = []

    def fake_send(
        settings: Settings,
        cfg: Any,
        recipients: list[str],
        subject: str,
        body: str,
        message_id: str | None = None,
    ) -> None:
        sent.append((cfg.sender, recipients, message_id))

    monkeypatch.setattr(carbonio_upgrade, "send_mail", fake_send)
    with Session(engine) as s, s.begin():
        s.execute(delete(AppSetting).where(AppSetting.key.in_(keys)))
    with TestClient(create_app(settings), base_url="https://testserver") as client:
        yield {"api": client, "settings": settings, "sent": sent}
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


def _mail_world(engine: Engine, agent_id: str, ip: str | None = "192.168.8.40") -> str:
    """A mailbox of the server, the fallback SMTP server of the notifications (outside), the
    address the agent calls from."""
    domain = f"m{uuid.uuid4().hex[:8]}.dz"
    mailbox = f"hb86@{domain}"
    with Session(engine) as s, s.begin():
        d = Domain(name=domain)
        s.add(d)
        s.flush()
        s.add(
            Account(
                domain_id=d.id,
                email=mailbox,
                carbonio_id=uuid.uuid4().hex,
                status=AccountStatus.ACTIVE,
            )
        )
        s.add(
            AppSetting(
                key="smtp",
                value={
                    "fallback_enabled": True,
                    "fallback_host": "smtp.gmail.com",
                    "fallback_username": "veille.lnhc@gmail.com",
                },
            )
        )
        a = s.get(Agent, uuid.UUID(agent_id))
        assert a is not None
        a.last_ip = ip
    return mailbox


def test_update_from_the_interface(env: dict[str, Any], engine: Engine, migrated: str) -> None:
    api, settings = env["api"], env["settings"]
    h = login(api, engine)
    agent = enroll(api, h)
    mailbox = _mail_world(engine, agent.id, None)
    with Session(engine) as s, s.begin():
        s.add(AppSetting(key="standby", value={"enabled": True, "interval_minutes": 15}))
    view = api.get("/api/carbonio-upgrade", headers=h).json()
    assert view["state"]["status"] == "idle" and view["custom"] == ["lnhc-branding"]
    assert view["agent_package"] == "0.2" and view["replication"] is True
    assert view["ssh_public_key"] == "ssh-ed25519 AAAAC3Nza carborewind"
    assert [s["id"] for s in view["steps"]][:3] == ["check", "replication", "backup"]
    assert view["external_address"] == "veille.lnhc@gmail.com"

    # The address is the one the agent calls from: unknown until it reports.
    body = {
        "password": ROOT_PW,
        "fingerprint": FINGERPRINT,
        "agent_id": agent.id,
        "test_mailbox": mailbox.upper(),
        "snapshot_taken": True,
    }
    r = api.post("/api/carbonio-upgrade/start", json=body, headers=h)
    assert r.status_code == 422 and "agent" in r.json()["detail"]
    with Session(engine) as s, s.begin():
        a = s.get(Agent, uuid.UUID(agent.id))
        assert a is not None
        a.last_ip = "192.168.8.40"
    assert [a["ip"] for a in api.get("/api/carbonio-upgrade", headers=h).json()["agents"]].count(
        "192.168.8.40"
    ) == 1
    r = api.post(
        "/api/carbonio-upgrade/start", json={**body, "test_mailbox": "nobody@x.dz"}, headers=h
    )
    assert r.status_code == 422 and "mailbox" in r.json()["detail"]
    body["snapshot_taken"] = False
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
    target = r.json()["state"]["target"]
    assert target["ip"] == "192.168.8.40" and target["test_mailbox"] == mailbox
    assert target["external"] == "veille.lnhc@gmail.com" and target["inbound"] is True
    assert (
        api.post(
            "/api/carbonio-upgrade/start", json={**body, "snapshot_taken": True}, headers=h
        ).status_code
        == 409
    )

    # The agent reports during the run (heartbeat after the reboot).
    with Session(engine) as s, s.begin():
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
    assert server.ran == ["postfix", "agent", "custom", "reboot", "verify", "mailsend", "mailcheck"]
    # Internal and outgoing messages from the server; the incoming one by the fallback SMTP.
    assert {k for k in ("mail-int.eml", "mail-out.eml") if k in server.files} == {
        "mail-int.eml",
        "mail-out.eml",
    }
    assert b"veille.lnhc@gmail.com" in server.files["mail-out.eml"]
    assert server.files["mail.from"] == f"{mailbox}\n".encode()
    [(sender, to, message_id)] = env["sent"]
    assert sender == "veille.lnhc@gmail.com" and to == [mailbox]
    assert message_id is not None and re.match(r"^<crw-[0-9a-f]{12}-in@", message_id)
    assert "OK" in "\n".join(state["steps"]["mailtest"]["log"])
    assert state["steps"]["rollback"]["log"][-1] == "not needed"
    assert server.files["agent.deb"] == b"DEB"
    assert server.files["custom/lnhc-branding/login.png"] == b"PNG"
    assert "lnhc-branding" in server.files["custom.sh"].decode()
    assert state["version_before"] == "Carbonio Release 26.9.2"
    assert state["version_after"] == "Carbonio Release 26.12.0"
    assert {k: st["status"] for k, st in state["steps"].items() if st["status"] != "done"} == {}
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
        "mailtest": False,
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
        "mailtest": False,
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


def test_mail_tests_fail_then_the_configuration_is_put_back(
    env: dict[str, Any], engine: Engine, migrated: str
) -> None:
    """The outgoing mail bounces after the update: saved configuration restored, tests again."""
    api, settings = env["api"], env["settings"]
    h = login(api, engine)
    agent = enroll(api, h)
    mailbox = _mail_world(engine, agent.id)
    with Session(engine) as s, s.begin():
        a = s.get(Agent, uuid.UUID(agent.id))
        assert a is not None
        a.role = "standby"  # the MX does not point here: no incoming test
        a.last_heartbeat_at = datetime.now(UTC) + timedelta(minutes=5)
    body = {
        "agent_id": agent.id,
        "fingerprint": FINGERPRINT,
        "snapshot_taken": True,
        "reboot": False,
        "custom": False,
        "test_mailbox": mailbox,
    }
    r = api.post("/api/carbonio-upgrade/start", json=body, headers=h)
    assert r.status_code == 202, r.text
    assert r.json()["state"]["target"]["inbound"] is False
    server = FakeServer()
    server.mail_broken = True
    _run(settings, server, migrated)
    state = api.get("/api/carbonio-upgrade", headers=h).json()["state"]
    assert state["status"] == "failed"
    assert "put back" in state["error"] and "mail works" in state["error"]
    assert state["steps"]["mailtest"]["status"] == "failed"
    assert "rejeté" in state["steps"]["mailtest"]["error"]
    assert state["steps"]["rollback"]["status"] == "done"
    assert server.ran[-4:] == ["mailcheck", "rollback", "mailsend", "mailcheck"]
    assert env["sent"] == []  # standby: no incoming test
    assert "MX" in "\n".join(state["steps"]["mailtest"]["log"])
    assert state["steps"]["resume"]["status"] == "pending"
    api.post("/api/carbonio-upgrade/finish", headers=h)


def test_mail_result() -> None:
    t = "crw-0123456789ab-out"
    amavis = f"{t} postfix/smtp[1]: A: to=<v@g.com>, relay=127.0.0.1[127.0.0.1]:10032, status=sent"
    assert carbonio_upgrade.mail_result(amavis, t, "out") == ("waiting", "")
    deferred = f"{t} postfix/smtp[2]: B: to=<v@g.com>, relay=none, status=deferred (timeout)"
    assert carbonio_upgrade.mail_result(f"{amavis}\n{deferred}", t, "out")[0] == "deferred"
    sent = f"{t} postfix/smtp[2]: B: to=<v@g.com>, relay=mx.g.com[1.2.3.4]:25, status=sent (ok)"
    assert carbonio_upgrade.mail_result(f"{amavis}\n{sent}", t, "out") == (
        "sent",
        "accepted by mx.g.com[1.2.3.4]:25",
    )
    assert carbonio_upgrade.mail_result(sent, "crw-0123456789ab-int", "int") == ("waiting", "")
    assert "bad; x" not in carbonio_upgrade.script("mailcheck", [t, "bad; x"])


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
    assert channel.command == "sudo -k -S -p '' env LANGUAGE= LC_ALL=C.UTF-8 pending-setups -a"
    # The sudo password first, then the cluster password at the prompt; none on a command line.
    assert channel.sent == [f"{ROOT_PW}\n".encode(), f"{MESH_PW}\n".encode()]
    assert MESH_PW not in channel.command and ROOT_PW not in channel.command
    assert any(line.endswith("********") for line in seen)
    channel = FakeChannel(list(chunks))
    _remote("root", channel).run_pty("pending-setups -a", MESH_PW, prompt=prompt)
    assert channel.command == "env LANGUAGE= LC_ALL=C.UTF-8 pending-setups -a"
    assert channel.sent == [f"{MESH_PW}\n".encode()]


def test_check_lists_what_the_dashboard_counts() -> None:
    """apt list --upgradable left a Carbonio package out: the candidate of APT (what the
    agent compares, widget of the dashboard) adds it."""
    listed = [{"name": "openssl", "to": "3.0.2-0ubuntu1.19", "from": "3.0.2-0ubuntu1.18"}]
    out = carbonio_upgrade.merge_candidates(
        listed,
        "CAND carbonio-appserver 4.19.0 4.20.1\nCAND bad;name 1 2\nnoise\n"
        "CAND openssl 3.0.2-0ubuntu1.18 3.0.2-0ubuntu1.19\n",
    )
    assert out == [
        {"name": "carbonio-appserver", "to": "4.20.1", "from": "4.19.0"},
        listed[0],
    ]
    assert "'" not in carbonio_upgrade.CARBONIO_CANDIDATES[9:-1]  # one quoted bash -c
    # A French server: the commands run in English, whose output is parsed.
    assert carbonio_upgrade.ENGLISH == "env LANGUAGE= LC_ALL=C.UTF-8 "
