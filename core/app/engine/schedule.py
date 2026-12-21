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
    enabled: bool = True


# The two text jobs are seeded OFF: n8n reads times to be confirmed with Prince before they are switched on.
DEFAULT_WINDOWS: tuple[Window, ...] = (
    Window("heartbeat", (0, 1, 2, 3, 4, 5, 6), "00:00", "23:59", 5),
    Window("queue_build", (0, 1, 2, 3, 4), "06:00", "19:00", 5, enabled=False),
    Window("text_release", (0, 1, 2, 3, 4), "09:00", "17:00", 120, enabled=False),
    Window("quota_release", (1, 2, 3, 4), "09:00", "09:10", 600, enabled=False),
    Window("voice_pump", (0, 1, 2, 3, 4), "12:00", "19:00", 3, enabled=False),
    # Slice 6. Times are n8n's (close-out moved from 17:00 to 19:15 after the last call window, to confirm with Prince).
    Window("close_out", (4,), "19:15", "19:25", 600, enabled=False),
    Window("health_check", (0, 1, 2, 3, 4, 5), "07:00", "19:30", 30, enabled=False),
    # every 30 minutes through the sending day, so a bounced reminder email falls back the same day (Prince, 12 Dec)
    Window("bounce_watch", (0, 1, 2, 3, 4, 5, 6), "06:30", "19:30", 30, enabled=False),
    Window("promise_recheck", (0, 1, 2, 3, 4, 5, 6), "09:00", "09:10", 600, enabled=False),
    Window("silence_watch", (0, 1, 2, 3, 4, 5, 6), "11:00", "11:10", 600, enabled=False),
    Window("weekly_report", (4,), "19:30", "19:40", 600, enabled=False),
    Window(
        "weekly_fix_csv", (1,), "16:00", "16:10", 600, enabled=False
    ),  # Tuesday: AR fixes Zoho before Wednesday approvals
    # Retries AR decisions the Sales Platform did not receive. Talks only to the Sales Platform, never to a client.
    Window("sales_decisions", (0, 1, 2, 3, 4, 5, 6), "00:00", "23:59", 5),
)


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
