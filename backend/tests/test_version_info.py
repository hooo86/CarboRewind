"""Release numbering: one VERSION file for the server, the agent and the interface."""

import json
import tomllib
from pathlib import Path

from carborewind_api import __version__
from carborewind_api.version_info import server_version, split_package_version

ROOT = Path(__file__).resolve().parents[2]


def test_one_release_everywhere() -> None:
    release = (ROOT / "VERSION").read_text().strip()
    parts = release.split(".")
    assert len(parts) == 3 and all(p.isdigit() for p in parts), release
    assert __version__ == release
    for project in ("backend", "agent"):
        data = tomllib.loads((ROOT / project / "pyproject.toml").read_text())
        assert data["project"]["version"] == release, project
    agent_init = (ROOT / "agent/src/carborewind_agent/__init__.py").read_text()
    assert f'__version__ = "{release}"' in agent_init
    package = json.loads((ROOT / "frontend/package.json").read_text())
    assert package["version"] == release
    changelog = (ROOT / "CHANGELOG.md").read_text()
    assert f"## [{release}]" in changelog, "CHANGELOG.md has no section for the release"


def test_server_version_file(tmp_path: Path) -> None:
    assert server_version(tmp_path)["version"] == __version__  # not installed
    (tmp_path / "version.json").write_text(
        json.dumps(
            {
                "version": "1.2.3",
                "commit": "abc1234",
                "commit_date": "2026-12-13T10:30:00+01:00",
                "installed_at": "2026-12-13T11:00:00+01:00",
            }
        )
    )
    assert server_version(tmp_path) == {
        "version": "1.2.3",
        "commit": "abc1234",
        "commit_date": "2026-12-13T10:30:00+01:00",
        "installed_at": "2026-12-13T11:00:00+01:00",
    }
    (tmp_path / "version.json").write_text('{"version": "<script>", "commit": "unknown"}')
    assert server_version(tmp_path)["version"] == __version__
    assert server_version(tmp_path)["commit"] is None


def test_split_package_version() -> None:
    assert split_package_version("1.0.0+202612131030.abc1234") == {
        "release": "1.0.0",
        "built": "2026-12-13 10:30",
        "commit": "abc1234",
    }
    old = "0.1.0~dev202612101200+ff00aa1"
    assert split_package_version(old) == {"release": old, "built": None, "commit": None}
    assert split_package_version(None)["release"] is None
