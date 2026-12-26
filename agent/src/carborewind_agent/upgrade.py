"""Agent update offered by the CarboRewind server (agent side of ``agent_upgrade``).

When the server publishes a newer package and the update is wanted (automatic, or asked
for this agent in the interface), the agent downloads it over its mTLS connection into the
ops directory, checks its SHA-256, and asks root to install it: root copies it out of the
agent's reach, checks the checksum again and the server's Ed25519 signature, then runs
``dpkg -i`` and restarts the agent. Only while no job is running; one attempt per version
every six hours.
"""

from __future__ import annotations

import hashlib
import logging
import os
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

from . import package_version
from .ops import Ops, OpsError
from .ops_apply import OPS_DIR

log = logging.getLogger(__name__)

CHECK_EVERY = 10 * 60
RETRY_AFTER = 6 * 3600


class Upgrader:
    def __init__(
        self,
        api: Any,
        ops: Ops,
        ops_dir: Path = OPS_DIR,
        version: Callable[[], str] = package_version,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._api = api
        self._ops = ops
        self._dir = ops_dir
        self._version = version
        self._clock = clock
        self._next_check = 0.0
        self._tried: dict[str, float] = {}  # version -> when

    def check(self, idle: bool) -> dict[str, Any] | None:
        """Install the offered version if it is due; returns root's answer when tried."""
        now = self._clock()
        if now < self._next_check:
            return None
        self._next_check = now + CHECK_EVERY
        current = self._version()
        offer = self._api.upgrade_offer(current)
        if not offer:
            return None
        version = str(offer.get("version") or "")
        if not version or version == current:
            return None
        tried = self._tried.get(version)
        if tried is not None and now - tried < RETRY_AFTER:
            return None
        if not idle:
            self._next_check = now + 60  # look again soon: jobs end
            return None
        self._tried[version] = now
        outcome = self._install(version, str(offer["sha256"]), str(offer["signature"]))
        try:
            self._api.upgrade_status(version, outcome)
        except Exception as exc:
            log.warning("update status not reported", extra={"error": str(exc)})
        return outcome

    def _install(self, version: str, sha256: str, signature: str) -> dict[str, Any]:
        self._dir.mkdir(parents=True, exist_ok=True)
        tmp = self._dir / ".agent.deb.tmp"
        digest = hashlib.sha256()

        class _Sink:
            def __init__(self, out: Any) -> None:
                self.out = out

            def write(self, chunk: bytes) -> None:
                digest.update(chunk)
                self.out.write(chunk)

        log.warning("agent update to %s: downloading", version)
        try:
            with open(tmp, "wb") as out:
                self._api.upgrade_download(_Sink(out))
            if digest.hexdigest() != sha256:
                tmp.unlink(missing_ok=True)
                return {"ok": False, "error": "downloaded package does not match its checksum"}
            os.chmod(tmp, 0o600)
            os.replace(tmp, self._dir / "agent.deb")
            status = self._ops.agent_upgrade(version, sha256, signature)
        except (OSError, OpsError) as exc:
            tmp.unlink(missing_ok=True)
            return {"ok": False, "error": str(exc)[:500]}
        except Exception as exc:
            tmp.unlink(missing_ok=True)
            return {"ok": False, "error": f"download: {exc}"[:500]}
        ok = bool(status.get("ok"))
        if ok:
            log.warning("agent update to %s started: the agent restarts", version)
        else:
            log.error("agent update refused", extra={"error": status.get("error")})
        return {"ok": ok, "error": status.get("error")}
