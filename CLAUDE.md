# Notes for Claude Code sessions

- Answer the user in French.
- Versions: each delivery gets a release number (SemVer, `VERSION` file). Before committing a
  delivery, run `scripts/release.sh X.Y.Z` (patch for fixes, minor for features or a database
  migration, major when a manual step is needed) and move the `[Unreleased]` entries into its
  section of `CHANGELOG.md`. `backend/tests/test_version_info.py` checks every file agrees.
  See `docs/versions.md`.
- Never commit secrets, nor the organisation's Excel data (addresses, phones).
