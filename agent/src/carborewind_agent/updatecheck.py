"""Is a Carbonio CE update available? Read-only check, every hour.

The agent compares, for each installed ``carbonio*`` package, the installed version with the
version APT would install (``apt-cache policy``: candidate, pinning respected). It never runs
``apt update`` nor installs anything: the package lists are those Ubuntu refreshes itself
(``apt-daily.timer``, twice a day), and their date is reported so that the interface can say
how fresh the answer is.

What is new: for the main packages to update, the entries of their changelog newer than the
installed version (``apt-get changelog``, read-only; nothing when the repository publishes
no changelog). Fetched once per new version, not every hour.

The version of Carbonio installed (``core_version``: carbonio-appserver) is reported too, so
that the interface can warn when the main server and the standby server differ.

The commands are run with a fixed argument list (no shell); the package names come from
``dpkg-query`` and are checked against the Debian package name syntax.
"""

from __future__ import annotations

import re
import subprocess
import time
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

CHECK_EVERY = 3600  # seconds
TIMEOUT = 60  # seconds per command
LISTS = Path("/var/lib/apt/lists")
MAX_PACKAGES = 400
MAX_LISTED = 50
NAME = re.compile(r"^[a-z0-9][a-z0-9+.-]{1,100}$")
CORE = ("carbonio-appserver", "carbonio-core", "carbonio")
# Changelogs fetched first for these (what users notice), then the others.
MAIN = ("carbonio-appserver", "carbonio-webui", "carbonio-mta", "carbonio-proxy", "carbonio-core")
MAX_CHANGELOGS = 5
MAX_CHANGES = 3000  # characters per package
ENTRY = re.compile(r"^(\S+) \(([^)\s]+)\) .*;")

Runner = Callable[[list[str]], str]


def _run(argv: list[str]) -> str:
    out = subprocess.run(  # noqa: S603 - fixed argv, no shell
        argv,
        capture_output=True,
        text=True,
        timeout=TIMEOUT,
        check=False,
        env={"LC_ALL": "C", "PATH": "/usr/bin:/bin:/usr/sbin:/sbin"},
    )
    if out.returncode != 0 and not out.stdout:
        raise RuntimeError((out.stderr or f"{argv[0]} failed").strip()[:300])
    return out.stdout


def installed(run: Runner = _run) -> dict[str, str]:
    """Installed Carbonio packages: {name: version}."""
    text = run(
        ["dpkg-query", "-W", "-f=${Package}\t${Version}\t${db:Status-Abbrev}\n", "carbonio*"]
    )
    out: dict[str, str] = {}
    for line in text.splitlines():
        parts = line.split("\t")
        if len(parts) >= 3 and parts[2].startswith("ii") and NAME.match(parts[0]) and parts[1]:
            out[parts[0]] = parts[1]
    return out


def candidates(names: list[str], run: Runner = _run) -> dict[str, str]:
    """Version APT would install for each package: {name: candidate} ("(none)" left out)."""
    out: dict[str, str] = {}
    for i in range(0, len(names), 100):
        current = None
        for line in run(["apt-cache", "policy", *names[i : i + 100]]).splitlines():
            if line and not line.startswith(" ") and line.endswith(":"):
                current = line[:-1].split(":")[0]  # "pkg:" or "pkg:amd64:"
            elif current and line.strip().startswith("Candidate:"):
                value = line.split(":", 1)[1].strip()
                if value and value != "(none)":
                    out[current] = value
    return out


def lists_date(lists: Path = LISTS) -> str | None:
    """When APT last refreshed its package lists (newest Release / InRelease file)."""
    try:
        times = [p.stat().st_mtime for p in lists.iterdir() if p.name.endswith("Release")]
    except OSError:
        return None
    return datetime.fromtimestamp(max(times), UTC).isoformat() if times else None


def changes(name: str, installed_version: str, run: Runner = _run) -> str:
    """Changelog entries newer than the installed version ("" when none is published)."""
    text = run(["apt-get", "changelog", "-qq", name])
    out: list[str] = []
    seen = False
    for line in text.splitlines():
        entry = ENTRY.match(line)
        if entry:
            if entry.group(2) == installed_version:
                break
            seen = True
        if seen:
            out.append(line.rstrip())
    return "\n".join(out).strip()[:MAX_CHANGES]


def core_version(have: dict[str, str]) -> str | None:
    return next((have[n] for n in CORE if n in have), None)


def check(run: Runner = _run, lists: Path = LISTS) -> dict[str, Any]:
    now = datetime.now(UTC).isoformat()
    try:
        have = installed(run)
        if not have:
            return {
                "checked_at": now,
                "installed": 0,
                "available": 0,
                "packages": [],
                "error": "no carbonio package installed",
                "lists_at": lists_date(lists),
            }
        names = sorted(have)[:MAX_PACKAGES]
        cand = candidates(names, run)
    except (OSError, RuntimeError, subprocess.TimeoutExpired) as exc:
        return {"checked_at": now, "error": str(exc)[:300], "lists_at": lists_date(lists)}
    upgradable = [
        {"name": n, "installed": have[n], "candidate": cand[n]}
        for n in names
        if n in cand and cand[n] != have[n]
    ]
    return {
        "checked_at": now,
        "core_version": core_version(have),
        "installed": len(have),
        "available": len(upgradable),
        "packages": upgradable[:MAX_LISTED],
        "lists_at": lists_date(lists),
        "error": None,
    }


class UpdateCheck:
    """Cached result, refreshed every :data:`CHECK_EVERY` seconds."""

    def __init__(self, run: Runner = _run, lists: Path = LISTS) -> None:
        self._run = run
        self._lists = lists
        self._last = 0.0
        self._result: dict[str, Any] | None = None
        self._changes: dict[tuple[str, str], str] = {}  # (name, candidate) -> text

    def _changes_of(self, packages: list[dict[str, Any]]) -> list[dict[str, Any]]:
        rank = {n: i for i, n in enumerate(MAIN)}
        chosen = sorted(packages, key=lambda p: rank.get(p["name"], len(MAIN)))
        out = []
        for p in chosen[:MAX_CHANGELOGS]:
            key = (p["name"], p["candidate"])
            if key not in self._changes:
                try:
                    self._changes[key] = changes(p["name"], p["installed"], self._run)
                except (OSError, RuntimeError, subprocess.TimeoutExpired):
                    self._changes[key] = ""
            if self._changes[key]:
                out.append(
                    {"name": p["name"], "candidate": p["candidate"], "text": self._changes[key]}
                )
        return out

    def report(self, now: float | None = None) -> dict[str, Any] | None:
        now = time.time() if now is None else now
        if self._result is None or now - self._last >= CHECK_EVERY:
            result = check(self._run, self._lists)
            if result.get("available"):
                result["changes"] = self._changes_of(result.get("packages") or [])
            self._result = result
            self._last = now
        return self._result
