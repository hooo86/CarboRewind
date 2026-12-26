"""The launcher /usr/bin/carborewind-agent keeps root only for the commands it lists: every
systemd unit of the package that runs as root must be one of them, otherwise the command is
re-executed as the agent user and refuses to work (``control ops must run as root``)."""

import re
from pathlib import Path

PACKAGING = Path(__file__).resolve().parents[2] / "deploy" / "packaging" / "agent"
LAUNCHER = PACKAGING / "carborewind-agent.sh"


def _root_commands() -> set[str]:
    """``first:second`` arguments of the units without a User= line (they run as root)."""
    found = set()
    for unit in PACKAGING.glob("*.service"):
        text = unit.read_text(encoding="utf-8")
        if re.search(r"(?m)^User=", text):
            continue
        match = re.search(r"(?m)^ExecStart=/usr/bin/carborewind-agent\s+(\S+)\s+(\S+)", text)
        assert match, f"{unit.name}: no carborewind-agent command"
        found.add(f"{match.group(1)}:{match.group(2)}")
    return found


def _kept_as_root() -> set[str]:
    text = LAUNCHER.read_text(encoding="utf-8")
    match = re.search(r'case "\$1:\$\{2:-\}" in\s*\n\s*([^)]+)\)', text)
    assert match, "case of the root commands not found in the launcher"
    return {p.strip() for p in match.group(1).split("|")}


def test_root_units_keep_root() -> None:
    commands = _root_commands()
    assert {"control:ops", "control:apply", "cert:apply", "storage:apply"} <= commands
    missing = commands - _kept_as_root()
    assert not missing, f"run as root by systemd but dropped to the agent user: {missing}"
