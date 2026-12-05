"""Mail server operations that need root, asked by the agent (``carborewind-ops.service``).

The unprivileged agent writes ``/var/lib/carborewind/ops/request.json``; the
``carborewind-ops.path`` unit then runs ``carborewind-agent control ops`` as root, which
reads the request defensively (regular file of the agent's user, small), deletes it and
accepts only:

* ``{"action": "queue_delete", "queue": "deferred", "ids": [...]}``: deletes messages from
  the Postfix queue with ``postsuper -d - <queue>``. The queue name must be one of the four
  Postfix queues and every id must be a queue id (letters and digits): the ids are given on
  standard input, never on a command line, and no shell is involved;
* ``{"action": "restart_mailbox"}``: ``su - zextras -c "zmmailboxdctl restart"`` (fixed
  command), e.g. so that an address just trusted in the invalid login filter is taken into
  account at once. Refused while apt / dpkg is running.

The outcome is written to ``status.json`` (root:carborewind 0640), with the request id.
"""

from __future__ import annotations

import json
import os
import pwd
import re
import subprocess
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from .autostart import package_manager_running
from .storage import AGENT_USER, StorageError
from .storage_apply import read_request

OPS_DIR = Path("/var/lib/carborewind/ops")
QUEUES = ("deferred", "hold", "active", "incoming")
QUEUE_ID = re.compile(r"[0-9A-Za-z]{5,32}")
MAX_IDS = 100
POSTSUPER = (Path("/opt/zextras/common/sbin/postsuper"), Path("/usr/sbin/postsuper"))
POSTFIX_CONF = Path("/opt/zextras/common/conf")
RESTART = ["/usr/bin/su", "-", "zextras", "-c", "zmmailboxdctl restart"]
TIMEOUT = 10 * 60
OUTPUT_TAIL = 2000
REQUEST_ID = re.compile(r"[0-9a-f]{32}")
DELETED = re.compile(r"Deleted:\s*(\d+)")


def _write_status(path: Path, status: dict[str, Any], gid: int) -> None:
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(status), encoding="utf-8")
    os.chown(tmp, 0, gid)
    os.chmod(tmp, 0o640)
    os.replace(tmp, path)


def postsuper_command(queue: str) -> list[str]:
    binary = next((p for p in POSTSUPER if p.exists()), None)
    if binary is None:
        raise FileNotFoundError("postsuper not found")
    conf = ["-c", str(POSTFIX_CONF)] if (POSTFIX_CONF / "main.cf").exists() else []
    return [str(binary), *conf, "-d", "-", queue]


def queue_delete(request: dict[str, Any], run: Any) -> dict[str, Any]:
    queue = request.get("queue")
    ids = request.get("ids")
    if queue not in QUEUES:
        return {"error": "unknown queue"}
    if (
        not isinstance(ids, list)
        or not 1 <= len(ids) <= MAX_IDS
        or not all(isinstance(i, str) and QUEUE_ID.fullmatch(i) for i in ids)
    ):
        return {"error": "invalid queue ids"}
    try:
        done = run(
            postsuper_command(str(queue)),
            input="".join(f"{i}\n" for i in ids),
            capture_output=True,
            text=True,
            timeout=120,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        return {"error": f"postsuper: {exc}"[:500]}
    output = ((done.stdout or "") + (done.stderr or ""))[-OUTPUT_TAIL:]
    match = DELETED.search(output)
    out: dict[str, Any] = {
        "returncode": done.returncode,
        "output": output,
        "deleted": int(match.group(1)) if match else 0,
    }
    if done.returncode != 0:
        out["error"] = f"postsuper failed ({done.returncode}): {output.strip()[-300:]}"
    return out


def restart_mailbox(run: Any) -> dict[str, Any]:
    if tool := package_manager_running():
        return {"error": f"packages being installed ({tool}): not restarted"}
    try:
        done = run(RESTART, capture_output=True, text=True, timeout=TIMEOUT, check=False)
    except (OSError, subprocess.TimeoutExpired) as exc:
        return {"error": f"zmmailboxdctl restart: {exc}"[:500]}
    output = ((done.stdout or "") + (done.stderr or ""))[-OUTPUT_TAIL:]
    out: dict[str, Any] = {"returncode": done.returncode, "output": output}
    if done.returncode != 0:
        out["error"] = f"zmmailboxdctl restart failed ({done.returncode})"
    return out


def apply(ops_dir: Path = OPS_DIR, run: Any = subprocess.run) -> dict[str, Any]:
    user = pwd.getpwnam(AGENT_USER)
    status: dict[str, Any] = {"at": datetime.now(UTC).isoformat(), "ok": False}
    try:
        request = read_request(ops_dir / "request.json", user.pw_uid)
    except StorageError as exc:
        status["error"] = str(exc)
        _write_status(ops_dir / "status.json", status, user.pw_gid)
        return status
    request_id = request.get("id")
    status["id"] = (
        request_id if isinstance(request_id, str) and REQUEST_ID.fullmatch(request_id) else None
    )
    action = request.get("action")
    status["action"] = action if action in ("queue_delete", "restart_mailbox") else None
    if action == "queue_delete":
        status.update(queue_delete(request, run))
    elif action == "restart_mailbox":
        status.update(restart_mailbox(run))
    else:
        status["error"] = "unknown action"
    status["ok"] = not status.get("error")
    _write_status(ops_dir / "status.json", status, user.pw_gid)
    return status


def apply_command() -> int:
    if os.geteuid() != 0:
        print("control ops must run as root (carborewind-ops.service)")
        return 2
    status = apply()
    print(json.dumps({k: v for k, v in status.items() if k != "output"}))
    return 0 if status.get("ok") else 1
