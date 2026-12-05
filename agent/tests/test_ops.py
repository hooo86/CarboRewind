"""Root operations asked by the agent: delete queued messages, restart the mailbox service."""

from __future__ import annotations

import json
import os
import subprocess
import threading
from pathlib import Path
from typing import Any

import pytest

from carborewind_agent import ops_apply
from carborewind_agent.ops import Ops, OpsError


@pytest.fixture
def ops_dir(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    import pwd

    me = pwd.getpwuid(os.getuid())
    monkeypatch.setattr(ops_apply.pwd, "getpwnam", lambda _name: me)
    monkeypatch.setattr(ops_apply.os, "chown", lambda *_a: None)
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
