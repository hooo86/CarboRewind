"""Store the encrypted backup of the CarboRewind server on the repository share (NAS 01).

The server streams the archive (already encrypted with a key the agent does not have);
it is written under ``<repository>/server/`` with a temporary name, synced, then renamed,
so a cut transfer never leaves a file that looks complete. The ``keep`` newest archives
are kept. The copy 02 replication mirrors this directory onto NAS 02.
"""

from __future__ import annotations

import hashlib
import os
import re
import uuid
from collections.abc import Callable
from pathlib import Path
from typing import Any, BinaryIO

NAME = re.compile(r"^carborewind-\d{8}-\d{6}\.crsb$")
MAGIC = b"CRSB1\n"
DIRECTORY = "server"


class ServerStoreError(Exception):
    pass


class _Hashing:
    def __init__(self, target: BinaryIO) -> None:
        self.target = target
        self.digest = hashlib.sha256()
        self.size = 0
        self.head = b""

    def write(self, data: bytes) -> int:
        if len(self.head) < len(MAGIC):
            self.head += data[: len(MAGIC) - len(self.head)]
        self.digest.update(data)
        self.size += len(data)
        return self.target.write(data)


def store(repo_root: Path, name: str, keep: int, download: Callable[[Any], None]) -> dict[str, Any]:
    """Write the archive ``download(sink)`` produces; returns what the server records."""
    if not NAME.match(name):
        raise ServerStoreError(f"invalid archive name {name!r}")
    directory = repo_root / DIRECTORY
    directory.mkdir(mode=0o700, exist_ok=True)
    target = directory / name
    tmp = directory / f".tmp-{uuid.uuid4().hex}"
    try:
        with open(tmp, "xb") as out:
            sink = _Hashing(out)
            download(sink)
            out.flush()
            os.fsync(out.fileno())
        if sink.head != MAGIC:
            raise ServerStoreError("the server did not send a CarboRewind archive")
        os.chmod(tmp, 0o600)
        os.replace(tmp, target)
    finally:
        tmp.unlink(missing_ok=True)
    fd = os.open(directory, os.O_RDONLY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)
    archives = sorted(
        (p for p in directory.iterdir() if NAME.match(p.name)), key=lambda p: p.name, reverse=True
    )
    deleted = []
    for old in archives[max(1, keep) :]:
        old.unlink(missing_ok=True)
        deleted.append(old.name)
    return {
        "file": name,
        "bytes": sink.size,
        "sha256": sink.digest.hexdigest(),
        "location": str(directory),
        "kept": min(len(archives), max(1, keep)),
        "deleted": deleted,
    }
