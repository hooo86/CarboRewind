"""Versions shown on the dashboard: this server's and its agents'.

The release is the ``VERSION`` file at the root of the repository (SemVer, also the Python
package version). ``install-server.sh`` writes ``version.json`` next to the server state with
that release and the build: the commit and its date. The agent package is versioned
``<release>+<commit date>.<commit>`` (``build-deb.sh``), which is what agents report.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from . import __version__
from .config import get_settings

VERSION_FILE = "version.json"
_PACKAGE = re.compile(r"^(?P<release>[0-9][0-9A-Za-z.~-]*?)(?:\+(?P<build>[0-9A-Za-z.~-]+))?$")
_TEXT = re.compile(r"^[0-9A-Za-z.+~:-]{0,64}$")


def server_version(state_dir: Path | None = None) -> dict[str, Any]:
    """``{"version", "commit", "commit_date", "installed_at"}`` of this installation (only the
    Python package version outside an installed server)."""
    directory = state_dir or get_settings().server_state_dir
    out: dict[str, Any] = {
        "version": __version__,
        "commit": None,
        "commit_date": None,
        "installed_at": None,
    }
    try:
        data = json.loads((directory / VERSION_FILE).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return out
    if not isinstance(data, dict):
        return out
    for key in out:
        value = data.get(key)
        if isinstance(value, str) and value and len(value) <= 64 and value != "unknown":
            if key in ("version", "commit") and not _TEXT.match(value):
                continue
            out[key] = value
    return out


def split_package_version(value: str | None) -> dict[str, str | None]:
    """``1.0.0+202612131030.abc1234`` → release 1.0.0, build date, commit. Versions built
    before the release numbering (``0.1.0~dev…+sha``) keep their raw form as release."""
    if not value:
        return {"release": None, "built": None, "commit": None}
    m = _PACKAGE.match(value)
    if m and m.group("build") and "~dev" not in value:
        build = m.group("build")
        stamp, _, commit = build.partition(".")
        if stamp.isdigit() and len(stamp) == 12:
            built = f"{stamp[:4]}-{stamp[4:6]}-{stamp[6:8]} {stamp[8:10]}:{stamp[10:12]}"
            return {"release": m.group("release"), "built": built, "commit": commit or None}
    return {"release": value, "built": None, "commit": None}
