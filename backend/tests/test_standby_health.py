"""Overall state of the standby server, as the dashboard shows it."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from carborewind_api.standby import StandbyConfig, health

NOW = datetime(2026, 12, 25, 20, 0, tzinfo=UTC)


@pytest.mark.parametrize(
    ("enabled", "interval", "failed", "lag_minutes", "silent_minutes", "expected"),
    [
        (True, 15, 0, 0, 0, ("ok", "ok")),
        (True, 15, 0, 59, 0, ("ok", "ok")),
        (True, 15, 0, 61, 0, ("late", "warn")),
        (True, 120, 0, 200, 0, ("ok", "ok")),  # a longer delay was asked
        (True, 120, 0, 241, 0, ("late", "warn")),
        (True, 15, 0, 25 * 60, 0, ("late", "bad")),
        (True, 15, 33, 0, 0, ("failing", "bad")),
        (True, 15, 33, 0, 16, ("silent", "bad")),  # the figures are old: said first
        (False, 15, 33, 0, 0, ("paused", "bad")),
    ],
)
def test_health(
    enabled: bool,
    interval: int,
    failed: int,
    lag_minutes: int,
    silent_minutes: int,
    expected: tuple[str, str],
) -> None:
    figures = {"failed": failed, "lag_seconds": lag_minutes * 60}
    seen = NOW - timedelta(minutes=silent_minutes)
    assert health(StandbyConfig(enabled, interval), figures, seen, NOW) == expected


def test_an_agent_never_seen_is_silent() -> None:
    figures = {"failed": 0, "lag_seconds": 0}
    assert health(StandbyConfig(True, 15), figures, None, NOW) == ("silent", "bad")
