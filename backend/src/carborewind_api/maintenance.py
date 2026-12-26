"""Storage maintenance windows (``app_settings`` row ``storage_maintenance``).

During a window (NAS scrubbing, snapshot reclaim, firmware update…) no job that reads or
writes the repository is handed to an agent: backups, restores, purges, copy 02, standby,
archiving, server backups. Jobs queued meanwhile (a policy due at 02:00, a manual backup)
wait and start once the window ends; nothing is lost and nothing fails. Jobs already
running when a window starts are not stopped (the agent waits for a share that goes away).

Windows repeat every week: days (0 = Monday) and a start and end time in the given time
zone; an end before the start crosses midnight. A one-off pause (``paused_until``) covers a
maintenance that does not repeat.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import UTC, datetime, time, timedelta
from typing import Any

from sqlalchemy import func
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from .db.models import AppSetting, JobKind
from .scheduling import CronError, zone

KEY = "storage_maintenance"
HHMM = re.compile(r"^([01]\d|2[0-3]):[0-5]\d$")
MAX_WINDOWS = 20

# Jobs that use the repository; migrations (IMAP to Carbonio) do not and keep running.
HELD = frozenset(
    {
        JobKind.BACKUP,
        JobKind.RESTORE,
        JobKind.CONFIG_BACKUP,
        JobKind.VERIFY,
        JobKind.PURGE,
        JobKind.REPLICATE,
        JobKind.ARCHIVE,
        JobKind.FETCH,
        JobKind.STANDBY_SYNC,
        JobKind.SERVER_BACKUP,
    }
)


@dataclass(frozen=True)
class Window:
    days: tuple[int, ...]
    start: str  # "HH:MM"
    end: str  # "HH:MM"; before (or equal to) start: ends the next day

    @classmethod
    def from_json(cls, data: dict[str, Any]) -> Window:
        days = tuple(sorted({int(d) for d in data.get("days", []) if 0 <= int(d) <= 6}))
        start, end = str(data.get("start", "")), str(data.get("end", ""))
        if not days or not HHMM.match(start) or not HHMM.match(end):
            raise ValueError("a window needs days and HH:MM times")
        return cls(days, start, end)

    def to_json(self) -> dict[str, Any]:
        return {"days": list(self.days), "start": self.start, "end": self.end}

    def _bounds(self, day: datetime) -> tuple[datetime, datetime]:
        h1, m1 = map(int, self.start.split(":"))
        h2, m2 = map(int, self.end.split(":"))
        start = datetime.combine(day.date(), time(h1, m1), tzinfo=day.tzinfo)
        end = datetime.combine(day.date(), time(h2, m2), tzinfo=day.tzinfo)
        if end <= start:
            end += timedelta(days=1)
        return start, end

    def active_until(self, local_now: datetime) -> datetime | None:
        """End of this window if ``local_now`` falls in it (started today or yesterday)."""
        for back in (0, 1):
            day = local_now - timedelta(days=back)
            if day.weekday() not in self.days:
                continue
            start, end = self._bounds(day)
            if start <= local_now < end:
                return end
        return None


@dataclass
class MaintenanceConfig:
    windows: list[Window] = field(default_factory=list)
    timezone: str = "UTC"
    paused_until: datetime | None = None

    @classmethod
    def from_json(cls, data: dict[str, Any] | None) -> MaintenanceConfig:
        data = data or {}
        windows = []
        for raw in data.get("windows", []):
            try:
                windows.append(Window.from_json(raw))
            except (ValueError, TypeError):
                continue  # a manual edit cannot stop the claims
        paused = data.get("paused_until")
        return cls(
            windows=windows,
            timezone=str(data.get("timezone") or "UTC"),
            paused_until=datetime.fromisoformat(paused) if paused else None,
        )

    def to_json(self) -> dict[str, Any]:
        return {
            "windows": [w.to_json() for w in self.windows],
            "timezone": self.timezone,
            "paused_until": self.paused_until.isoformat() if self.paused_until else None,
        }

    def active_until(self, now: datetime) -> datetime | None:
        """When the maintenance in progress at ``now`` ends (UTC), None outside one."""
        ends = []
        if self.paused_until is not None and now < self.paused_until:
            ends.append(self.paused_until.astimezone(UTC))
        try:
            tz = zone(self.timezone)
        except CronError:
            tz = zone("UTC")
        local = now.astimezone(tz)
        for window in self.windows:
            end = window.active_until(local)
            if end is not None:
                ends.append(end.astimezone(UTC))
        if not ends:
            return None
        # Windows that touch or overlap: the maintenance lasts until the last one ends.
        until = max(ends)
        while True:
            later = [e for w in self.windows if (e := w.active_until(until.astimezone(tz)))]
            nxt = max((e.astimezone(UTC) for e in later), default=None)
            if nxt is None or nxt <= until:
                return until
            until = nxt


async def load(db: AsyncSession) -> MaintenanceConfig:
    row = await db.get(AppSetting, KEY)
    return MaintenanceConfig.from_json(row.value if row else None)


async def save(db: AsyncSession, cfg: MaintenanceConfig) -> None:
    value = cfg.to_json()
    await db.execute(
        insert(AppSetting)
        .values(key=KEY, value=value, updated_at=func.now())
        .on_conflict_do_update(
            index_elements=["key"], set_={"value": value, "updated_at": func.now()}
        )
    )


async def active_until(db: AsyncSession, now: datetime) -> datetime | None:
    return (await load(db)).active_until(now)
