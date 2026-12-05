"""Carbonio CE update check: installed vs candidate versions, read-only."""

from __future__ import annotations

import os
from pathlib import Path

import pytest

from carborewind_agent.updatecheck import CHECK_EVERY, UpdateCheck, check

DPKG = (
    "carbonio-core\t4.0.18-1jammy\tii \n"
    "carbonio-appserver\t4.0.18-1jammy\tii \n"
    "carbonio-old\t1.0\trc \n"  # removed, config left: not installed
    "carbonio-proxy\t4.0.20-1jammy\tii \n"
)
POLICY = """carbonio-appserver:
  Installed: 4.0.18-1jammy
  Candidate: 4.0.20-1jammy
  Version table:
carbonio-core:amd64:
  Installed: 4.0.18-1jammy
  Candidate: 4.0.19-1jammy
carbonio-proxy:
  Installed: 4.0.20-1jammy
  Candidate: 4.0.20-1jammy
"""


def fake(calls: list[list[str]]):  # type: ignore[no-untyped-def]
    def run(argv: list[str]) -> str:
        calls.append(argv)
        return DPKG if argv[0] == "dpkg-query" else POLICY

    return run


def test_lists_the_packages_to_update(tmp_path: Path) -> None:
    (tmp_path / "x_InRelease").write_text("")
    os.utime(tmp_path / "x_InRelease", (1_800_000_000, 1_800_000_000))
    calls: list[list[str]] = []
    out = check(fake(calls), tmp_path)
    assert out["installed"] == 3 and out["available"] == 2 and out["error"] is None
    assert out["packages"] == [
        {"name": "carbonio-appserver", "installed": "4.0.18-1jammy", "candidate": "4.0.20-1jammy"},
        {"name": "carbonio-core", "installed": "4.0.18-1jammy", "candidate": "4.0.19-1jammy"},
    ]
    assert out["lists_at"].startswith("2027-01-15")
    # Fixed argument lists, no shell; only read-only commands.
    assert calls[1] == [
        "apt-cache",
        "policy",
        "carbonio-appserver",
        "carbonio-core",
        "carbonio-proxy",
    ]


def test_errors_and_cache(tmp_path: Path) -> None:
    def broken(argv: list[str]) -> str:
        raise RuntimeError("dpkg-query: not found")

    assert check(broken, tmp_path)["error"] == "dpkg-query: not found"
    calls: list[list[str]] = []
    watch = UpdateCheck(fake(calls), tmp_path)
    first = watch.report(1000.0)
    assert watch.report(1000.0 + CHECK_EVERY - 1) is first

    def checks() -> int:
        return len([c for c in calls if c[0] in ("dpkg-query", "apt-cache")])

    assert checks() == 2
    watch.report(1000.0 + CHECK_EVERY)
    assert checks() == 4


@pytest.mark.parametrize("name", ["carbonio;rm", "-carbonio", "Carbonio"])
def test_unexpected_names_are_ignored(name: str, tmp_path: Path) -> None:
    def run(argv: list[str]) -> str:
        return f"{name}\t1\tii \n" if argv[0] == "dpkg-query" else ""

    assert check(run, tmp_path)["installed"] == 0


CHANGELOG = """carbonio-appserver (4.0.20-1jammy) jammy; urgency=medium

  * New: share calendars with external users
  * Fix: IMAP IDLE disconnects

 -- Zextras <packages@zextras.com>  Mon, 30 Nov 2026 10:00:00 +0000

carbonio-appserver (4.0.19-1jammy) jammy; urgency=medium

  * Fix: webmail search

 -- Zextras <packages@zextras.com>  Mon, 16 Nov 2026 10:00:00 +0000

carbonio-appserver (4.0.18-1jammy) jammy; urgency=medium

  * Already installed: not shown
"""


def test_whats_new_and_core_version(tmp_path: Path) -> None:
    calls: list[list[str]] = []

    def run(argv: list[str]) -> str:
        calls.append(argv)
        if argv[0] == "dpkg-query":
            return DPKG
        if argv[:2] == ["apt-get", "changelog"]:
            if argv[-1] == "carbonio-core":
                raise RuntimeError("E: Failed to fetch changelog")
            return CHANGELOG
        return POLICY

    watch = UpdateCheck(run, tmp_path)
    out = watch.report(1000.0)
    assert out is not None and out["core_version"] == "4.0.18-1jammy"
    (change,) = out["changes"]  # carbonio-core publishes no changelog: left out
    assert change["name"] == "carbonio-appserver" and change["candidate"] == "4.0.20-1jammy"
    assert "share calendars" in change["text"] and "webmail search" in change["text"]
    assert "Already installed" not in change["text"]
    assert ["apt-get", "changelog", "-qq", "carbonio-appserver"] in calls
    fetched = len([c for c in calls if c[0] == "apt-get"])
    watch.report(1000.0 + CHECK_EVERY)  # same versions: changelogs not fetched again
    assert len([c for c in calls if c[0] == "apt-get"]) == fetched
