"""CarboRewind agent: runs on the Carbonio host and executes backup / restore jobs."""

from pathlib import Path

__version__ = "2.2.6"

# Written by build-deb.sh: the Debian version of the installed package
# (<release>+<commit date>.<sha>, e.g. 1.0.0+202612131030.abc1234), which is what an
# update compares.
PACKAGE_VERSION_FILE = Path("/opt/carborewind-agent/VERSION")


def package_version(path: Path = PACKAGE_VERSION_FILE) -> str:
    """Version of the installed package, or the Python one outside a package."""
    try:
        text = path.read_text(encoding="ascii").strip()
    except (OSError, UnicodeDecodeError):
        return __version__
    return text[:100] or __version__
