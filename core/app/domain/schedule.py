"""Collection Schedule (Zoho CRM Accounts.Collection_Schedule, multi-select: Any Day(s), Monday ... Friday).
The same reading as the dashboard's schedule.ts: 'Any Days', 'Any Day', 'anyday' and 'any' all mean every day; an empty
or unreadable schedule is allowed too. Pure."""

import re
from collections.abc import Iterable

_DAYS = ("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday")
_SHORT = {
    "mon": 0,
    "tue": 1,
    "tues": 1,
    "wed": 2,
    "thu": 3,
    "thur": 3,
    "thurs": 3,
    "fri": 4,
    "sat": 5,
    "sun": 6,
}
_ANY_PHRASE = re.compile(r"^\s*any\s*days?\s*$")
_ANY = re.compile(r"^any(day|days)?$")


def parse_schedule(value: Iterable[object] | str | None) -> tuple[bool, set[int]]:
    """(any day, listed weekdays as 0=Monday ... 6=Sunday)."""
    raw = ",".join(str(x) for x in value) if value and not isinstance(value, str) else str(value or "")
    tokens: list[str] = []
    for part in re.split(r"[,;/|&]+|\s+and\s+", re.sub(r"[\[\]\"']", " ", raw.lower())):
        for t in [part] if _ANY_PHRASE.match(part) else part.split():
            t = re.sub(r"[^a-z]", "", t)
            if t:
                tokens.append(t)
    any_day, days = False, set[int]()
    for t in tokens:
        if _ANY.match(t):
            any_day = True
            continue
        for short, idx in _SHORT.items():
            if t == short or (t.startswith(short) and len(t) >= 3 and _DAYS[idx].startswith(t)):
                days.add(idx)
                break
    return any_day, days


def schedule_allows(value: Iterable[object] | str | None, weekday: str) -> bool:
    """May this account be collected on `weekday` (a name such as 'Wednesday')?"""
    any_day, days = parse_schedule(value)
    return any_day or not days or _DAYS.index(weekday.lower()) in days
