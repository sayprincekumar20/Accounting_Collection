"""When a job is due: a Manila weekday, a daily window and a minimum gap since its last run. Pure, no database."""

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo


@dataclass(frozen=True)
class Window:
    job: str
    days: tuple[int, ...]  # Monday = 0
    start: str  # "HH:MM"
    end: str  # "HH:MM", inclusive to the minute
    every_minutes: int
    tz: str = "Asia/Manila"


DEFAULT_WINDOWS: tuple[Window, ...] = (Window("heartbeat", (0, 1, 2, 3, 4, 5, 6), "00:00", "23:59", 5),)


def is_due(window: Window, now_utc: datetime, last_run_utc: datetime | None) -> bool:
    if now_utc.tzinfo is None:
        raise ValueError("now_utc must be timezone-aware")
    local = now_utc.astimezone(ZoneInfo(window.tz))
    if local.weekday() not in window.days:
        return False
    hhmm = local.strftime("%H:%M")
    if not window.start <= hhmm <= window.end:
        return False
    if last_run_utc is None:
        return True
    return now_utc.astimezone(UTC) - last_run_utc.astimezone(UTC) >= timedelta(minutes=window.every_minutes)
