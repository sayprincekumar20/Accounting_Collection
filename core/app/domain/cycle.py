"""The weekly collection cycle runs Monday 00:00 to Sunday 23:59, Manila time (UTC+8, no daylight saving).
(Prince, 10 Dec 2026: before that it ran Wednesday to Tuesday.)"""

from datetime import UTC, datetime, timedelta

MANILA = timedelta(hours=8)
# An approval made on Saturday or Sunday counts for the next week: the week it was made in has no sending day left.
WEEKEND = timedelta(days=2)


def manila_today(now: datetime | None = None) -> str:
    """Today's date in Manila as YYYY-MM-DD."""
    now = now or datetime.now(UTC)
    return (now.astimezone(UTC) + MANILA).date().isoformat()


def cycle_start(now: datetime | None = None) -> datetime:
    """The instant (UTC) of the most recent Monday 00:00 in Manila."""
    now = now or datetime.now(UTC)
    manila = now.astimezone(UTC) + MANILA
    back = manila.weekday()  # Monday = 0
    midnight = datetime(manila.year, manila.month, manila.day, tzinfo=UTC) - timedelta(days=back)
    return midnight - MANILA


def approval_counts(approved_at: datetime | None, week_start: datetime) -> bool:
    """Whether an approval belongs to the week that starts at `week_start`: made during it, or on the weekend just before."""
    return approved_at is not None and approved_at >= week_start - WEEKEND
