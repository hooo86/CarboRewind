from datetime import UTC, datetime, timedelta

from carborewind_api.maintenance import MaintenanceConfig, Window

# 2026-12-20 is a Sunday (weekday 6).
SUNDAY = datetime(2026, 12, 20, tzinfo=UTC)


def at(day: datetime, hhmm: str) -> datetime:
    h, m = map(int, hhmm.split(":"))
    return day.replace(hour=h, minute=m)


def test_window_of_the_day() -> None:
    cfg = MaintenanceConfig([Window((6,), "01:30", "03:00")])
    assert cfg.active_until(at(SUNDAY, "01:29")) is None
    assert cfg.active_until(at(SUNDAY, "01:30")) == at(SUNDAY, "03:00")
    assert cfg.active_until(at(SUNDAY, "02:59")) == at(SUNDAY, "03:00")
    assert cfg.active_until(at(SUNDAY, "03:00")) is None
    assert cfg.active_until(at(SUNDAY - timedelta(days=1), "02:00")) is None  # Saturday


def test_window_across_midnight_and_time_zone() -> None:
    # Saturday 23:00 to Sunday 04:00, Algiers time (UTC+1).
    cfg = MaintenanceConfig([Window((5,), "23:00", "04:00")], timezone="Africa/Algiers")
    assert cfg.active_until(at(SUNDAY, "02:00")) == at(SUNDAY, "03:00")
    assert cfg.active_until(at(SUNDAY - timedelta(days=1), "21:59")) is None
    assert cfg.active_until(at(SUNDAY - timedelta(days=1), "22:00")) == at(SUNDAY, "03:00")


def test_touching_windows_and_pause() -> None:
    cfg = MaintenanceConfig(
        [Window((6,), "01:00", "02:00"), Window((6,), "02:00", "05:00")],
        paused_until=at(SUNDAY, "01:30"),
    )
    assert cfg.active_until(at(SUNDAY, "01:15")) == at(SUNDAY, "05:00")
    pause = MaintenanceConfig(paused_until=at(SUNDAY, "12:00"))
    assert pause.active_until(at(SUNDAY, "11:00")) == at(SUNDAY, "12:00")
    assert pause.active_until(at(SUNDAY, "12:00")) is None


def test_bad_windows_are_ignored_when_read() -> None:
    cfg = MaintenanceConfig.from_json(
        {
            "windows": [{"days": [], "start": "01:00", "end": "02:00"}, {"days": [6]}],
            "timezone": "Nowhere/City",
        }
    )
    assert cfg.windows == [] and cfg.active_until(SUNDAY) is None
    round_trip = MaintenanceConfig.from_json(
        MaintenanceConfig([Window((0, 6), "01:00", "02:00")], "UTC", SUNDAY).to_json()
    )
    assert round_trip.windows[0].days == (0, 6) and round_trip.paused_until == SUNDAY
