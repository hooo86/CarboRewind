"""Ask root for a mail server operation (agent side of :mod:`.ops_apply`).

One request at a time: the path unit may miss a second write made while the first one is
being applied, so a new request waits for the outcome of the previous one.
"""

from __future__ import annotations

import json
import os
import threading
import time
import uuid
from pathlib import Path
from typing import Any

from .ops_apply import OPS_DIR


class OpsError(Exception):
    pass


class Ops:
    def __init__(self, ops_dir: Path = OPS_DIR, poll: float = 0.5) -> None:
        self.ops_dir = ops_dir
        self.poll = poll
        self._lock = threading.Lock()
        self._last: str | None = None  # id of the last request written

    def _status(self) -> dict[str, Any] | None:
        try:
            data = json.loads((self.ops_dir / "status.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None
        return data if isinstance(data, dict) else None

    def _wait(self, request_id: str, timeout: float) -> dict[str, Any] | None:
        deadline = time.monotonic() + timeout
        while True:
            status = self._status()
            if status is not None and status.get("id") == request_id:
                return status
            if time.monotonic() >= deadline:
                return None
            time.sleep(self.poll)

    def request(self, action: str, wait: float, **fields: Any) -> dict[str, Any] | None:
        """Write the request; with ``wait`` > 0, the outcome (:class:`OpsError` if root did
        not answer in time: carborewind-ops.path missing or stopped)."""
        with self._lock:
            if self._last is not None:
                self._wait(self._last, 5 * 60)  # previous one (e.g. a restart) first
            request = {"id": uuid.uuid4().hex, "action": action, **fields}
            self.ops_dir.mkdir(parents=True, exist_ok=True)
            tmp = self.ops_dir / ".request.json.tmp"
            tmp.write_text(json.dumps(request), encoding="utf-8")
            os.replace(tmp, self.ops_dir / "request.json")  # the path unit sees one write
            self._last = request["id"]
            if wait <= 0:
                return None
            status = self._wait(request["id"], wait)
            if status is None:
                self._last = None  # nobody applies requests: do not wait for it next time
                raise OpsError("no answer from carborewind-ops.service (update the agent package)")
            return status

    def queue_delete(self, queue: str, ids: list[str], wait: float = 60) -> dict[str, Any]:
        status = self.request("queue_delete", wait, queue=queue, ids=ids)
        assert status is not None  # noqa: S101 - wait > 0
        return status

    def restart_mailbox(self) -> None:
        self.request("restart_mailbox", 0)

    def agent_upgrade(
        self, version: str, sha256: str, signature: str, wait: float = 180
    ) -> dict[str, Any]:
        """Install ``agent.deb`` (already in the ops directory) once root has checked it."""
        status = self.request(
            "agent_upgrade", wait, version=version, sha256=sha256, signature=signature
        )
        assert status is not None  # noqa: S101 - wait > 0
        return status
