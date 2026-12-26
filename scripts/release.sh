#!/usr/bin/env bash
# Number a release: scripts/release.sh 1.1.0
#
# Writes the version into VERSION, the Python packages (pyproject, __init__, uv.lock), the
# interface (package.json, package-lock.json) and opens its section in CHANGELOG.md with what
# was under [Unreleased]. Nothing is committed: check with `git diff`, then commit.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
NEW="${1:-}"
[[ "$NEW" =~ ^[0-9]+\.[0-9]+\.[0-9]+$ ]] || { echo "usage: $0 X.Y.Z" >&2; exit 2; }
OLD="$(tr -d '[:space:]' < "$ROOT/VERSION")"
[ "$NEW" != "$OLD" ] || { echo "already $OLD" >&2; exit 1; }
python3 - "$ROOT" "$OLD" "$NEW" "$(date +%F)" <<'PY'
import pathlib, re, sys
root, old, new, day = pathlib.Path(sys.argv[1]), *sys.argv[2:]
def sub(path, pattern, repl, count=1):
    p = root / path
    text, n = re.subn(pattern, repl, p.read_text(), count=count)
    if n == 0:
        sys.exit(f"{path}: version not found")
    p.write_text(text)
(root / "VERSION").write_text(new + "\n")
for project, name in (("backend", "carborewind-api"), ("agent", "carborewind-agent")):
    sub(f"{project}/pyproject.toml", r'(?m)^version = "[^"]+"', f'version = "{new}"')
    sub(f"{project}/uv.lock", rf'(name = "{name}"\nversion = )"[^"]+"', rf'\1"{new}"')
sub("backend/src/carborewind_api/__init__.py", r'__version__ = "[^"]+"', f'__version__ = "{new}"')
sub("agent/src/carborewind_agent/__init__.py", r'__version__ = "[^"]+"', f'__version__ = "{new}"')
sub("frontend/package.json", r'"version": "[^"]+"', f'"version": "{new}"')
sub("frontend/package-lock.json", r'("name": "carborewind[^"]*",\n\s*"version": )"[^"]+"', rf'\1"{new}"', 2)
sub("CHANGELOG.md", r"## \[Unreleased\]\n", f"## [Unreleased]\n\n## [{new}] - {day}\n")
PY
echo "$OLD -> $NEW: check with git diff, then commit."
