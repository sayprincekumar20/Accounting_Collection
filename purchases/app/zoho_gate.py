"""COPY of core/app/zoho_gate.py (same contract, core/docs/zoho-gate.md): keep the two in step.

Shared Zoho rate limiter: one budget for every service that calls the same Zoho organisation.

rgf-core (collections) and rgf-purchases are separate services with separate databases, but Zoho counts their calls
together (about 100 a minute and a daily limit per plan). Both take a slot here, in the small shared database
`zoho_gate`, before every Zoho call. The contract (tables and the atomic statement) is in core/docs/zoho-gate.md;
rgf-purchases keeps its own copy of this file, so neither service imports the other's code.

Windows use the database clock, so the services agree even if their own clocks differ:
- minute: the current minute; when full the caller waits for the next one.
- day: the Manila calendar day; when full the call is refused with ZohoBudgetExhausted.

Priority: `essential` calls (webhook work, manual syncs, live reads) always run while there is budget; `routine`
calls (scheduled pulls, imports) are refused once the organisation has used ROUTINE_SHARE of its daily limit.

If the gate database cannot be reached, the service falls back to its in-process gate and logs it once, so a gate
problem never stops collections.
"""

import logging
import random
import time
from collections.abc import Callable
from dataclasses import dataclass

from sqlalchemy import create_engine, text
from sqlalchemy.engine import Engine
from sqlalchemy.exc import SQLAlchemyError

log = logging.getLogger(__name__)

ROUTINE_SHARE = 0.85
DEFAULT_ORG_MINUTE_LIMIT = 90  # Zoho allows 100; used when zoho_limits has no minute row for the organisation
TZ = "Asia/Manila"

SCHEMA = """
create table if not exists zoho_budget (
    scope        text        not null,
    window_kind  text        not null check (window_kind in ('minute', 'day')),
    window_start timestamptz not null,
    used         integer     not null default 0,
    primary key (scope, window_kind, window_start)
);
create table if not exists zoho_limits (
    scope       text        not null,
    window_kind text        not null check (window_kind in ('minute', 'day')),
    max_calls   integer     not null check (max_calls > 0),
    note        text        not null default '',
    updated_at  timestamptz not null default now(),
    primary key (scope, window_kind)
);
"""

WINDOW_START = {
    "minute": "date_trunc('minute', now())",
    "day": f"(date_trunc('day', now() at time zone '{TZ}') at time zone '{TZ}')",
}

TAKE = """
insert into zoho_budget as b (scope, window_kind, window_start, used)
values (:scope, :kind, {start}, 1)
on conflict (scope, window_kind, window_start) do update set used = b.used + 1
where (cast(:max as integer) is null or b.used < cast(:max as integer))
returning used
"""


class ZohoBudgetExhausted(Exception):
    """The day's Zoho budget (or the routine share of it) is used up: try again tomorrow or as essential."""


class MinuteFull(Exception):
    pass


@dataclass
class Usage:
    scope: str
    minute: int
    day: int
    day_limit: int | None


class SharedGate:
    def __init__(
        self,
        url: str,
        org_id: str,
        service: str,
        minute_limit: int = 60,
        day_limit: int = 0,
        sleep: Callable[[float], None] = time.sleep,
        engine: Engine | None = None,
    ):
        self.org = f"org:{org_id or 'default'}"
        self.svc = f"svc:{org_id or 'default'}:{service}"
        self.minute_limit = max(1, minute_limit)
        self.day_limit = day_limit if day_limit > 0 else None
        self.sleep = sleep
        self.engine = engine or create_engine(
            url, pool_pre_ping=True, pool_size=2, max_overflow=2, future=True
        )
        self._ready = False

    def ensure_schema(self) -> None:
        if self._ready:
            return
        with self.engine.begin() as conn:
            conn.execute(text("select pg_advisory_xact_lock(hashtext('zoho_gate_schema'))"))
            for stmt in filter(None, (s.strip() for s in SCHEMA.split(";"))):
                conn.execute(text(stmt))
        self._ready = True

    def _org_limits(self, conn) -> tuple[int, int | None]:
        rows = dict(
            conn.execute(
                text("select window_kind, max_calls from zoho_limits where scope = :s"), {"s": self.org}
            ).all()
        )
        return int(rows.get("minute") or DEFAULT_ORG_MINUTE_LIMIT), rows.get("day")

    def _take_once(self, priority: str) -> None:
        with self.engine.begin() as conn:
            org_minute, org_day = self._org_limits(conn)
            if priority == "routine" and org_day:
                used = conn.execute(
                    text(
                        f"select used from zoho_budget where scope = :s and window_kind = 'day' "
                        f"and window_start = {WINDOW_START['day']}"
                    ),
                    {"s": self.org},
                ).scalar()
                if (used or 0) >= int(org_day * ROUTINE_SHARE):
                    raise ZohoBudgetExhausted(
                        f"routine Zoho calls paused: {used} of {org_day} used today (limit {ROUTINE_SHARE:.0%})"
                    )
            # Always the same order, so two services can never deadlock on these rows.
            steps = (
                (self.svc, "minute", self.minute_limit),
                (self.org, "minute", org_minute),
                (self.svc, "day", self.day_limit),
                (self.org, "day", org_day),
            )
            for scope, kind, limit in steps:
                got = conn.execute(
                    text(TAKE.format(start=WINDOW_START[kind])), {"scope": scope, "kind": kind, "max": limit}
                ).scalar()
                if got is None:  # full: the transaction is rolled back, so nothing was counted
                    if kind == "minute":
                        raise MinuteFull()
                    who = "this service's" if scope == self.svc else "the organisation's"
                    raise ZohoBudgetExhausted(f"{who} Zoho budget for today ({limit} calls) is used up")
        if random.random() < 0.002:
            self._cleanup()

    def wait(self, priority: str = "essential") -> None:
        """Take one Zoho call slot. Waits while the minute is full; raises ZohoBudgetExhausted for the day."""
        self.ensure_schema()
        while True:
            try:
                self._take_once(priority)
                return
            except MinuteFull:
                self.sleep(max(60.5 - time.time() % 60, 0.5))

    def usage(self) -> list[Usage]:
        """Today's counts for the organisation and every service (for status pages)."""
        self.ensure_schema()
        with self.engine.connect() as conn:
            _, org_day = self._org_limits(conn)
            rows = conn.execute(
                text(
                    "select scope, "
                    f"coalesce(max(used) filter (where window_kind = 'minute' and window_start = {WINDOW_START['minute']}), 0), "
                    f"coalesce(max(used) filter (where window_kind = 'day' and window_start = {WINDOW_START['day']}), 0) "
                    "from zoho_budget where scope = :org or scope like :svc group by scope order by scope"
                ),
                {"org": self.org, "svc": self.org.replace("org:", "svc:") + ":%"},
            ).all()
        return [
            Usage(
                scope=s,
                minute=int(m),
                day=int(d),
                day_limit=org_day if s == self.org else (self.day_limit if s == self.svc else None),
            )
            for s, m, d in rows
        ]

    def _cleanup(self) -> None:
        try:
            with self.engine.begin() as conn:
                conn.execute(
                    text(
                        "delete from zoho_budget where (window_kind = 'minute' and window_start < now() - interval '2 days') "
                        "or (window_kind = 'day' and window_start < now() - interval '120 days')"
                    )
                )
        except SQLAlchemyError:
            log.warning("zoho gate cleanup failed", exc_info=True)


class FallbackGate:
    """Uses the shared gate; if its database is unreachable, uses the in-process gate instead (logged once)."""

    def __init__(self, shared: SharedGate, local):
        self.shared, self.local = shared, local
        self.sleep = local.sleep
        self._warned = False

    def wait(self, priority: str = "essential") -> None:
        try:
            self.shared.wait(priority)
        except ZohoBudgetExhausted:
            raise
        except SQLAlchemyError as exc:
            if not self._warned:
                log.error("zoho gate database unreachable, using the in-process gate: %s", str(exc)[:200])
                self._warned = True
            self.local.wait()
