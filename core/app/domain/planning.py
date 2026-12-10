"""The day an approved client is texted and called (Prince, 10 Dec 2026). Pure.

- Its preferred day(s) (Zoho CRM Collection Schedule, Monday to Friday) if one is still ahead this week, counted from the
  approval (or the week's start, for an approval made on the weekend before).
- Otherwise (no preference, "Any Day", only weekend days, or the preferred day already passed): Wednesday to Friday.
- A day still counts until 17:00 Manila, when the text window closes. Nothing is planned on Saturday or Sunday.
"""

from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from app.domain.schedule import parse_schedule

MANILA = ZoneInfo("Asia/Manila")
SEND_DAYS = (0, 1, 2, 3, 4)  # Monday to Friday
DEFAULT_DAYS = (2, 3, 4)  # Wednesday to Friday
LAST_SEND = time(17, 0)


def planned_day(schedule: object, approved_at: datetime, week_start: datetime) -> tuple[date | None, str]:
    """-> (date, "preference" | "default"), or (None, "no_day_left") when the week has no sending day left."""
    start = max(approved_at, week_start).astimezone(MANILA)
    monday = week_start.astimezone(MANILA).date()
    days = [monday + timedelta(days=i) for i in SEND_DAYS]
    open_days = [d for d in days if d > start.date() or (d == start.date() and start.time() < LAST_SEND)]
    any_day, listed = parse_schedule(schedule)  # type: ignore[arg-type]
    preferred = set() if any_day else {d for d in listed if d in SEND_DAYS}
    if preferred:
        for d in open_days:
            if d.weekday() in preferred:
                return d, "preference"
    for d in open_days:
        if d.weekday() in DEFAULT_DAYS:
            return d, "default"
    return None, "no_day_left"
