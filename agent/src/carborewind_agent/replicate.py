"""Copy 02: mirror the repository onto a second share.

The repository is made of immutable, encrypted, content-addressed files, so a mirror is a
plain file copy: files missing on the copy (or of a different size, e.g. left by a crash)
are copied atomically (temporary name, ``fsync``, rename), and blobs or manifests that the
purge removed from the repository are removed from the copy too, so that both follow the
same retention. Nothing is decrypted: the copy is as useless without the key file as the
original. To restore from it, point ``CARBOREWIND_AGENT_REPOSITORY_PATH`` at the copy.

The copy must survive what happens to the repository. A file is removed from it only once
the source confirms that it is gone; a directory that cannot be listed stops the job. When
the source is another repository (started again from scratch), the old copy is not
overwritten: it is moved into ``previous/``, where it remains a complete repository.

The copy must be a network mount: if the share is not mounted, its mount point is a plain
local directory and writing there would silently fill the Carbonio server's disk.
"""

from __future__ import annotations

import json
import logging
import os
import shutil
import uuid
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from .storage import NETWORK_FS, mount_info

MIRRORED = ("blobs", "manifests", "archives", "server")  # deletions are mirrored only below these
PREVIOUS = "previous"  # copies of earlier repositories, set aside
SKIPPED = ("locks", PREVIOUS)
IDENTITY = ("config.json", "keys/master.json")

log = logging.getLogger(__name__)


class ReplicaError(Exception):
    pass


@dataclass
class ReplicaResult:
    files: int = 0
    copied: int = 0
    copied_bytes: int = 0
    deleted: int = 0
    errors: list[str] = field(default_factory=list)
    set_aside: str | None = None  # where the copy of an earlier repository went

    def to_payload(self) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "files": self.files,
            "copied": self.copied,
            "copied_bytes": self.copied_bytes,
            "deleted": self.deleted,
            "errors": self.errors[:50],
            "error_count": len(self.errors),
        }
        if self.set_aside:
            payload["set_aside"] = self.set_aside
        return payload


def _unlistable(exc: OSError) -> None:
    """``os.walk`` ignores these by default: the files below would look deleted."""
    raise ReplicaError(f"cannot list {exc.filename}: {exc.strerror or exc}") from exc


def _files(root: Path) -> dict[str, int]:
    out: dict[str, int] = {}
    for dirpath, dirnames, filenames in os.walk(root, onerror=_unlistable):
        rel = Path(dirpath).relative_to(root)
        if rel.parts[:1] and rel.parts[0] in SKIPPED:
            dirnames[:] = []
            continue
        for name in filenames:
            if name.startswith(".tmp"):
                continue
            path = Path(dirpath) / name
            out[str(rel / name)] = path.stat().st_size
    return out


def _copy(source: Path, target: Path) -> None:
    target.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    tmp = target.parent / f".tmp-{uuid.uuid4().hex}"
    try:
        with open(source, "rb") as src, open(tmp, "xb") as dst:
            shutil.copyfileobj(src, dst, 1024 * 1024)
            dst.flush()
            os.fsync(dst.fileno())
        os.chmod(tmp, 0o600)
        os.replace(tmp, target)
    finally:
        tmp.unlink(missing_ok=True)


def _repository_id(root: Path) -> str | None:
    try:
        return str(json.loads((root / "config.json").read_bytes())["repository_id"])
    except FileNotFoundError:
        return None
    except (ValueError, KeyError, TypeError) as exc:
        raise ReplicaError(f"{root / 'config.json'} is damaged") from exc


def _set_aside_other(source: Path, target: Path) -> str | None:
    """Move the copy of another repository into ``previous/``; its path, if there was one."""
    theirs = _repository_id(target)
    if theirs is None or theirs == _repository_id(source):
        return None
    stamp = datetime.now(UTC).strftime("%Y%m%d-%H%M%S")
    aside = target / PREVIOUS / f"{stamp}-{uuid.uuid4().hex[:8]}"
    aside.mkdir(parents=True, mode=0o700)
    # config.json last: if this is interrupted, the next run still sees another repository.
    for name in (*MIRRORED, "keys", "config.json"):
        if (target / name).exists():
            os.rename(target / name, aside / name)
    (aside / "locks").mkdir(exist_ok=True, mode=0o700)
    log.warning("copy 02 held another repository: moved to %s", aside)
    return str(aside)


def _gone(path: Path) -> bool:
    """True only when the file system answers that the file does not exist."""
    try:
        path.lstat()
    except FileNotFoundError:
        return True
    return False


def replicate(
    source: Path, target: Path, *, require_mount: bool = True, min_free_bytes: int = 0
) -> ReplicaResult:
    """Make ``target`` a copy of the repository ``source``."""
    if not (source / "config.json").exists():
        raise ReplicaError(f"{source} is not a repository")
    if require_mount:
        info = mount_info(target.parent if not target.exists() else target)
        if info is None or info.fstype not in NETWORK_FS:
            raise ReplicaError(f"copy 02 is not mounted ({target.parent}): nothing written")
    target.mkdir(parents=True, exist_ok=True, mode=0o700)
    result = ReplicaResult()
    wanted = _files(source)
    result.set_aside = _set_aside_other(source, target)
    present = _files(target)
    for name in MIRRORED:
        if any(Path(rel).parts[0] == name for rel in present) and not (source / name).is_dir():
            raise ReplicaError(f"{source / name} is missing: copy 02 left untouched")
    result.files = len(wanted)
    # config.json last: a copy is only "a repository" once its content is there.
    order = sorted(wanted, key=lambda rel: (rel == "config.json", rel))
    for rel in order:
        size = wanted[rel]
        # The repository's identity and key are small: compared by content, so a new
        # repository (same sizes) never leaves the copy with the old key.
        if present.get(rel) == size and (
            rel not in IDENTITY or (source / rel).read_bytes() == (target / rel).read_bytes()
        ):
            continue
        if min_free_bytes:
            st = os.statvfs(target)
            if st.f_bavail * st.f_frsize - size < min_free_bytes:
                result.errors.append(f"copy 02 is full: stopped before {rel}")
                break
        try:
            _copy(source / rel, target / rel)
        except OSError as exc:
            result.errors.append(f"{rel}: {exc.strerror or exc}")
            continue
        result.copied += 1
        result.copied_bytes += size
    for rel in present.keys() - wanted.keys():
        if Path(rel).parts[:1] and Path(rel).parts[0] in MIRRORED:
            try:
                if not _gone(source / rel):
                    result.errors.append(f"{rel}: missing from the listing, but still there")
                    continue
                (target / rel).unlink()
                result.deleted += 1
            except OSError as exc:
                result.errors.append(f"{rel}: {exc.strerror or exc}")
    (target / "locks").mkdir(exist_ok=True, mode=0o700)
    return result
