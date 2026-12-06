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
  account at once. Refused while apt / dpkg is running;
* ``{"action": "agent_upgrade", "version": ..., "sha256": ..., "signature": ...}``: installs
  the agent package the agent downloaded to ``agent.deb``. It is first copied into a
  root-only directory (the agent cannot change it afterwards), then its SHA-256 must match
  and its **Ed25519 signature** must verify with the public key shipped in the installed
  package (``/usr/share/carborewind-agent/update.pub``, written at build time; the private
  key never leaves the CarboRewind server). The package must be ``carborewind-agent``, of the
  announced version, newer than the installed one. ``dpkg -i`` then runs in a transient unit
  (``systemd-run``, so that it survives the restart of the agent) with a fixed command.

The outcome is written to ``status.json`` (root:carborewind 0640), with the request id.
"""

from __future__ import annotations

import base64
import hashlib
import json
import os
import pwd
import re
import stat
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
UPDATE_KEY = Path("/usr/share/carborewind-agent/update.pub")
STAGING = Path("/var/lib/carborewind-upgrade")
MAX_PACKAGE = 400 * 1024 * 1024
VERSION = re.compile(r"[0-9][0-9A-Za-z.+~:-]{0,63}")
SHA256 = re.compile(r"[0-9a-f]{64}")
# Fixed command (no request data in it): install the staged package, restart the agent.
UPGRADE = [
    "/usr/bin/systemd-run",
    "--unit=carborewind-agent-upgrade",
    "--collect",
    "--description=CarboRewind agent update",
    "/bin/sh",
    "-c",
    f"/usr/bin/dpkg -i {STAGING}/agent.deb && /bin/systemctl try-restart carborewind-agent",
]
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


def signed_message(version: str, sha256: str) -> bytes:
    """What the CarboRewind server signs for one agent package."""
    return f"carborewind-agent {version} {sha256}".encode()


def verify_signature(key_file: Path, version: str, sha256: str, signature: str) -> str | None:
    """None when the signature is good, else why not."""
    from cryptography.exceptions import InvalidSignature
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
    from cryptography.hazmat.primitives.serialization import load_pem_public_key

    try:
        key = load_pem_public_key(key_file.read_bytes())
    except (OSError, ValueError) as exc:
        return (
            f"no update key in the installed package ({key_file}): update it by hand once ({exc})"
        )
    if not isinstance(key, Ed25519PublicKey):
        return "the update key is not an Ed25519 key"
    try:
        key.verify(base64.b64decode(signature, validate=True), signed_message(version, sha256))
    except (InvalidSignature, ValueError):
        return "bad signature: package refused"
    return None


def _stage(source: Path, staging: Path, owner_uid: int) -> str:
    """Copy the agent's download into the root-only directory; returns its SHA-256."""
    fd = os.open(source, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    try:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode) or info.st_uid != owner_uid:
            raise ValueError("the package is not a regular file of the agent's user")
        if info.st_size > MAX_PACKAGE:
            raise ValueError("the package is too large")
        staging.mkdir(mode=0o700, exist_ok=True)
        if os.geteuid() == 0:
            os.chown(staging, 0, 0)
        os.chmod(staging, 0o700)
        digest = hashlib.sha256()
        target = staging / "agent.deb"
        tmp = staging / ".agent.deb.tmp"
        with open(tmp, "wb") as out, os.fdopen(os.dup(fd), "rb") as src:
            copied = 0
            while chunk := src.read(1024 * 1024):
                copied += len(chunk)
                if copied > MAX_PACKAGE:
                    raise ValueError("the package is too large")
                digest.update(chunk)
                out.write(chunk)
        os.chmod(tmp, 0o600)
        os.replace(tmp, target)
        return digest.hexdigest()
    finally:
        os.close(fd)


def _field(run: Any, package: Path, name: str) -> str:
    done = run(
        ["/usr/bin/dpkg-deb", "-f", str(package), name],
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    return (done.stdout or "").strip() if done.returncode == 0 else ""


def agent_upgrade(
    request: dict[str, Any],
    run: Any,
    owner_uid: int,
    ops_dir: Path = OPS_DIR,
    staging: Path = STAGING,
    key_file: Path = UPDATE_KEY,
) -> dict[str, Any]:
    version, sha256, signature = (request.get(k) for k in ("version", "sha256", "signature"))
    if not isinstance(version, str) or not VERSION.fullmatch(version):
        return {"error": "invalid version"}
    if not isinstance(sha256, str) or not SHA256.fullmatch(sha256):
        return {"error": "invalid sha256"}
    if not isinstance(signature, str) or not 1 <= len(signature) <= 200:
        return {"error": "invalid signature"}
    if tool := package_manager_running():
        return {"error": f"packages being installed ({tool}): try again later"}
    try:
        got = _stage(ops_dir / "agent.deb", staging, owner_uid)
    except (OSError, ValueError) as exc:
        return {"error": f"package: {exc}"[:500]}
    finally:
        (ops_dir / "agent.deb").unlink(missing_ok=True)
    package = staging / "agent.deb"
    if got != sha256:
        package.unlink(missing_ok=True)
        return {"error": "the package does not match its checksum"}
    if problem := verify_signature(key_file, version, sha256, signature):
        package.unlink(missing_ok=True)
        return {"error": problem}
    # Signed by the server: only now is the file read by dpkg.
    if _field(run, package, "Package") != "carborewind-agent":
        return {"error": "not a carborewind-agent package"}
    if _field(run, package, "Version") != version:
        return {"error": "the package version is not the announced one"}
    installed = run(
        ["/usr/bin/dpkg-query", "-W", "-f=${Version}", "carborewind-agent"],
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    current = (installed.stdout or "").strip()
    if current:
        newer = run(
            ["/usr/bin/dpkg", "--compare-versions", version, "gt", current],
            capture_output=True,
            timeout=60,
            check=False,
        )
        if newer.returncode != 0:
            return {"error": f"{version} is not newer than the installed {current}"}
    try:
        done = run(UPGRADE, capture_output=True, text=True, timeout=60, check=False)
    except (OSError, subprocess.TimeoutExpired) as exc:
        return {"error": f"systemd-run: {exc}"[:500]}
    output = ((done.stdout or "") + (done.stderr or ""))[-OUTPUT_TAIL:]
    out: dict[str, Any] = {"returncode": done.returncode, "output": output, "from": current}
    if done.returncode != 0:
        out["error"] = f"update not started ({done.returncode}): {output.strip()[-300:]}"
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
    actions = ("queue_delete", "restart_mailbox", "agent_upgrade")
    status["action"] = action if action in actions else None
    if action == "queue_delete":
        status.update(queue_delete(request, run))
    elif action == "restart_mailbox":
        status.update(restart_mailbox(run))
    elif action == "agent_upgrade":
        status.update(agent_upgrade(request, run, user.pw_uid, ops_dir))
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
