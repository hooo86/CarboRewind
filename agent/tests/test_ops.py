"""Root operations asked by the agent: delete queued messages, restart the mailbox service."""

from __future__ import annotations

import json
import os
import subprocess
import threading
from pathlib import Path
from typing import Any

import pytest

from carborewind_agent import ops_apply, storage_apply
from carborewind_agent.ops import Ops, OpsError


@pytest.fixture
def ops_dir(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    import pwd

    me = pwd.getpwuid(os.getuid())
    monkeypatch.setattr(ops_apply.pwd, "getpwnam", lambda _name: me)
    monkeypatch.setattr(ops_apply.os, "chown", lambda *_a: None)
    monkeypatch.setattr(storage_apply, "ROOT_UID", os.getuid())
    monkeypatch.setattr(ops_apply, "package_manager_running", lambda: None)
    postsuper = tmp_path / "postsuper"
    postsuper.write_text("")
    monkeypatch.setattr(ops_apply, "POSTSUPER", (tmp_path / "missing", postsuper))
    monkeypatch.setattr(ops_apply, "POSTFIX_CONF", tmp_path / "conf")
    path = tmp_path / "ops"
    path.mkdir()
    return path


def _ask(path: Path, request: dict[str, Any]) -> None:
    (path / "request.json").write_text(json.dumps(request))


def test_queue_delete_runs_postsuper_with_ids_on_stdin(ops_dir: Path) -> None:
    calls: list[tuple[list[str], str]] = []

    def run(cmd: list[str], **kw: Any) -> subprocess.CompletedProcess[str]:
        calls.append((cmd, kw["input"]))
        return subprocess.CompletedProcess(cmd, 0, "", "postsuper: Deleted: 2 messages\n")

    (ops_dir.parent / "conf").mkdir()
    (ops_dir.parent / "conf" / "main.cf").write_text("")
    _ask(
        ops_dir,
        {
            "id": "a" * 32,
            "action": "queue_delete",
            "queue": "deferred",
            "ids": ["4XyZabc123", "6AE741413C3"],
        },
    )
    status = ops_apply.apply(ops_dir, run=run)
    assert status["ok"] is True and status["deleted"] == 2 and status["id"] == "a" * 32
    cmd, stdin = calls[0]
    assert cmd == [
        str(ops_dir.parent / "postsuper"),
        "-c",
        str(ops_dir.parent / "conf"),
        "-d",
        "-",
        "deferred",
    ]
    assert stdin == "4XyZabc123\n6AE741413C3\n"
    assert not (ops_dir / "request.json").exists()
    assert json.loads((ops_dir / "status.json").read_text())["deleted"] == 2


def test_queue_delete_refuses_bad_input(ops_dir: Path) -> None:
    def run(*_a: Any, **_kw: Any) -> None:
        raise AssertionError("must not run")

    for bad in (
        {"queue": "deferred; rm -rf /", "ids": ["ABCDE1"]},
        {"queue": "deferred", "ids": ["ABCDE1", "x y"]},
        {"queue": "deferred", "ids": ["-d ALL"]},
        {"queue": "deferred", "ids": []},
        {"queue": "deferred", "ids": "ABCDE1"},
    ):
        _ask(ops_dir, {"id": "b" * 32, "action": "queue_delete", **bad})
        assert ops_apply.apply(ops_dir, run=run)["ok"] is False, bad
    _ask(ops_dir, {"id": "b" * 32, "action": "shell", "cmd": "id"})
    assert ops_apply.apply(ops_dir, run=run)["error"] == "unknown action"


def test_queue_delete_reports_postsuper_failure(ops_dir: Path) -> None:
    def run(cmd: list[str], **_kw: Any) -> subprocess.CompletedProcess[str]:
        return subprocess.CompletedProcess(cmd, 1, "", "postsuper: fatal: not owner\n")

    _ask(ops_dir, {"id": "c" * 32, "action": "queue_delete", "queue": "hold", "ids": ["ABCDE1"]})
    status = ops_apply.apply(ops_dir, run=run)
    assert status["ok"] is False and "not owner" in status["error"]


def test_restart_mailbox_runs_the_fixed_command(
    ops_dir: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls: list[list[str]] = []

    def run(cmd: list[str], **_kw: Any) -> subprocess.CompletedProcess[str]:
        calls.append(cmd)
        return subprocess.CompletedProcess(cmd, 0, "Restarting mailboxd...done.\n", "")

    _ask(ops_dir, {"id": "d" * 32, "action": "restart_mailbox", "cmd": "reboot"})
    assert ops_apply.apply(ops_dir, run=run)["ok"] is True
    assert calls == [["/usr/bin/su", "-", "zextras", "-c", "zmmailboxdctl restart"]]
    monkeypatch.setattr(ops_apply, "package_manager_running", lambda: "dpkg")
    _ask(ops_dir, {"id": "e" * 32, "action": "restart_mailbox"})
    assert "packages being installed" in ops_apply.apply(ops_dir, run=run)["error"]


def test_agent_side_waits_for_root(ops_dir: Path) -> None:
    def root() -> None:  # what carborewind-ops.service does when the file appears
        for _ in range(200):
            if (ops_dir / "request.json").exists():
                break
            threading.Event().wait(0.01)
        ops_apply.apply(
            ops_dir,
            run=lambda cmd, **kw: subprocess.CompletedProcess(cmd, 0, "Deleted: 1 message", ""),
        )

    thread = threading.Thread(target=root)
    thread.start()
    status = Ops(ops_dir, poll=0.01).queue_delete("deferred", ["ABCDE1"], wait=5)
    thread.join(5)
    assert status["ok"] is True and status["deleted"] == 1


def test_agent_side_without_root_helper(tmp_path: Path) -> None:
    ops = Ops(tmp_path, poll=0.01)
    with pytest.raises(OpsError, match="update the agent package"):
        ops.queue_delete("deferred", ["ABCDE1"], wait=0.05)
    ops.restart_mailbox()  # fire and forget: the request is written
    assert json.loads((tmp_path / "request.json").read_text())["action"] == "restart_mailbox"


# ------------------------------------------------------------------ agent update


def _signing_key(tmp_path: Path) -> tuple[Any, Path]:
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

    key = Ed25519PrivateKey.generate()
    pub = tmp_path / "update.pub"
    pub.write_bytes(
        key.public_key().public_bytes(
            serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo
        )
    )
    return key, pub


def _offer(key: Any, data: bytes, version: str) -> dict[str, str]:
    import base64
    import hashlib

    sha = hashlib.sha256(data).hexdigest()
    sig = base64.b64encode(key.sign(ops_apply.signed_message(version, sha))).decode()
    return {"version": version, "sha256": sha, "signature": sig}


def _dpkg(package: str = "carborewind-agent", version: str = "0.2", installed: str = "0.1"):
    calls: list[list[str]] = []

    def run(cmd: list[str], **_kw: Any) -> subprocess.CompletedProcess[str]:
        calls.append(cmd)
        if cmd[:2] == ["/usr/bin/dpkg-deb", "-f"]:
            return subprocess.CompletedProcess(cmd, 0, package if cmd[3] == "Package" else version)
        if cmd[0] == "/usr/bin/dpkg-query":
            return subprocess.CompletedProcess(cmd, 0, installed, "")
        if cmd[:2] == ["/usr/bin/dpkg", "--compare-versions"]:
            newer = cmd[2] > cmd[4]  # good enough for these versions
            return subprocess.CompletedProcess(cmd, 0 if newer else 1, "", "")
        return subprocess.CompletedProcess(cmd, 0, "Running as unit: x.service\n", "")

    return run, calls


def test_agent_upgrade_installs_a_signed_package_through_systemd_run(
    ops_dir: Path, tmp_path: Path
) -> None:
    key, pub = _signing_key(tmp_path)
    staging = tmp_path / "staging"
    data = b"!<arch>\ndebian package"
    (ops_dir / "agent.deb").write_bytes(data)
    run, calls = _dpkg()
    out = ops_apply.agent_upgrade(_offer(key, data, "0.2"), run, os.getuid(), ops_dir, staging, pub)
    assert out.get("error") is None, out
    assert calls[-1] == ops_apply.UPGRADE
    assert "dpkg -i /var/lib/carborewind-upgrade/agent.deb" in calls[-1][-1]
    assert (staging / "agent.deb").read_bytes() == data  # out of the agent's reach
    assert not (ops_dir / "agent.deb").exists()


def test_agent_upgrade_refuses_bad_signature_checksum_name_and_downgrade(
    ops_dir: Path, tmp_path: Path
) -> None:
    key, pub = _signing_key(tmp_path)
    (tmp_path / "other").mkdir()
    other, _ = _signing_key(tmp_path / "other")
    staging = tmp_path / "staging"
    data = b"package"

    def attempt(offer: dict[str, str], run: Any = None, key_file: Path = pub) -> dict[str, Any]:
        (ops_dir / "agent.deb").write_bytes(data)
        run = run or _dpkg()[0]
        return ops_apply.agent_upgrade(offer, run, os.getuid(), ops_dir, staging, key_file)

    # Signed by another key (a compromised agent account cannot forge it).
    run, calls = _dpkg()
    assert "bad signature" in attempt(_offer(other, data, "0.2"), run)["error"]
    assert not any(c[0] == "/usr/bin/dpkg-deb" for c in calls)  # never parsed
    assert not (staging / "agent.deb").exists()
    # Content changed after signing.
    bad = {**_offer(key, data, "0.2"), "sha256": "0" * 64}
    assert "checksum" in attempt(bad)["error"]
    # No key in the installed package (older agents): update by hand once.
    assert "by hand" in attempt(_offer(key, data, "0.2"), key_file=tmp_path / "none")["error"]
    # Another package, another version, not newer.
    assert "not a carborewind-agent" in attempt(_offer(key, data, "0.2"), _dpkg("evil")[0])["error"]
    assert "announced" in attempt(_offer(key, data, "0.2"), _dpkg(version="0.3")[0])["error"]
    old = _dpkg(version="0.1", installed="0.2")[0]
    assert "not newer" in attempt(_offer(key, data, "0.1"), old)["error"]
    # Request fields are checked before anything else.
    assert attempt({"version": "1; reboot", "sha256": "0" * 64, "signature": "x"}) == {
        "error": "invalid version"
    }
    # A symbolic link is refused (O_NOFOLLOW).
    (ops_dir / "agent.deb").unlink(missing_ok=True)
    (ops_dir / "agent.deb").symlink_to(pub)
    out = ops_apply.agent_upgrade(
        _offer(key, data, "0.2"), _dpkg()[0], os.getuid(), ops_dir, staging, pub
    )
    assert out["error"].startswith("package:")


def test_upgrader_waits_for_idle_and_tries_each_version_once(tmp_path: Path) -> None:
    import hashlib

    from carborewind_agent.upgrade import CHECK_EVERY, RETRY_AFTER, Upgrader

    data = b"the new package"
    now = [1000.0]
    reports: list[tuple[str, dict[str, Any]]] = []
    asked: list[dict[str, Any]] = []

    class Api:
        def upgrade_offer(self, version: str) -> dict[str, Any] | None:
            assert version == "0.1"
            return {"version": "0.2", "sha256": hashlib.sha256(data).hexdigest(), "signature": "s"}

        def upgrade_download(self, sink: Any) -> None:
            sink.write(data)

        def upgrade_status(self, version: str, outcome: dict[str, Any]) -> None:
            reports.append((version, outcome))

    class FakeOps:
        def agent_upgrade(self, version: str, sha256: str, signature: str) -> dict[str, Any]:
            asked.append({"version": version, "file": (tmp_path / "agent.deb").read_bytes()})
            return {"ok": True}

    up = Upgrader(Api(), FakeOps(), tmp_path, version=lambda: "0.1", clock=lambda: now[0])  # type: ignore[arg-type]
    assert up.check(idle=False) is None and asked == []  # a job is running
    now[0] += 30
    assert up.check(idle=True) is None  # checks again after a minute, not before
    now[0] += 31
    assert up.check(idle=True) == {"ok": True, "error": None}
    assert asked == [{"version": "0.2", "file": data}] and reports[0][0] == "0.2"
    now[0] += CHECK_EVERY
    assert up.check(idle=True) is None  # same version: not again before RETRY_AFTER
    now[0] += RETRY_AFTER
    assert up.check(idle=True) is not None


def test_upgrader_refuses_a_corrupted_download(tmp_path: Path) -> None:
    from carborewind_agent.upgrade import Upgrader

    class Api:
        def upgrade_offer(self, version: str) -> dict[str, Any]:
            return {"version": "0.2", "sha256": "0" * 64, "signature": "s"}

        def upgrade_download(self, sink: Any) -> None:
            sink.write(b"truncated")

        def upgrade_status(self, version: str, outcome: dict[str, Any]) -> None:
            pass

    class FakeOps:
        def agent_upgrade(self, *_a: Any) -> dict[str, Any]:
            raise AssertionError("root must not be asked")

    up = Upgrader(Api(), FakeOps(), tmp_path, version=lambda: "0.1")  # type: ignore[arg-type]
    out = up.check(idle=True)
    assert out is not None and "checksum" in out["error"]
    assert not (tmp_path / "agent.deb").exists()
