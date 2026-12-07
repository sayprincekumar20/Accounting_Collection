# Reminder engine, slice 1: foundations. Implementation plan

> **For agentic workers:** REQUIRED SUB-SKILL: superpowers:executing-plans (inline). Steps use checkbox syntax.

**Goal:** the safe skeleton every later slice sits on: engine tables, a two-layer fail-closed kill switch, a sender that sends nothing
(DryRunSender), a leader-locked scheduler with Manila schedule, and the engine status/kill-switch API. Nothing here can reach a client.

**Architecture:** new package `core/app/engine/`. Tables are additive (migration 0020). The kill switch is checked by one function
(`guard.check_send`) that every sender will call after `outbound.ensure_allowed`. The scheduler is an in-process asyncio loop that runs
registered jobs when their schedule window is due, only on the process holding a Postgres advisory lock. No new dependency.

**Tech stack:** FastAPI, SQLAlchemy 2, Alembic, PostgreSQL 16, pytest, ruff (existing).

**Spec:** `core/docs/superpowers/specs/2026-12-07-reminder-engine-design.md` (sections 5, 9-12, 14, 15 slice 1).

## Global Constraints
- Outbound stays locked (`OUTBOUND_ENABLED` false); no module in this slice calls any provider. HTTP is blocked in the new tests.
- The backend never writes to Zoho. Nothing goes live without the owner's explicit permission. No n8n dependency.
- Timezone `Asia/Manila`. Channels: `sms, viber, whatsapp, email, voice` (from `app.outbound.CHANNELS`).
- Kill switch fails closed: if its state cannot be read, nothing is sent.
- Every API write needs `require_service` + `acting_user` and writes an `audit_log` row (`app.audit.record`).
- Conventions: ruff format/check clean; `core && ruff check . && ruff format --check . && python -m pytest`; Postgres started with
  `pg_ctlcluster 16 main start`; tests use the `db` / `client` fixtures; no customer data.

## Review Focus
- Kill switch row missing or DB error while checking: blocked, never allowed.
- Two schedulers started at once: only one runs jobs (advisory lock).
- Scheduler tick at a Manila boundary (Wed 00:00, DST-free but UTC offset +8) fires the right window.
- A job that raises must not stop the loop and must be recorded in `engine_runs` with the error.
- DryRunSender must not import or reach any provider module; asserted by a test that makes sockets raise.

## File structure
- Create `app/engine/__init__.py`, `app/engine/control.py` (kill state), `app/engine/guard.py` (check_send), `app/engine/dryrun.py`
  (DryRunSender), `app/engine/schedule.py` (pure due-window logic), `app/engine/scheduler.py` (loop, leader lock, job registry),
  `app/api/engine.py` (API), `migrations/versions/0020_engine_foundations.py`.
- Modify `app/models.py` (new tables), `app/main.py` (router, scheduler task), `app/config.py` (`engine_scheduler_enabled: bool = False`),
  `tests/conftest.py` (truncate), `tests/test_tools.py` and `tests/test_api.py` (head "0020", switch count), `tests/test_outbound_lock.py`.

---

### Task 1: Tables, migration 0020, seed rows
**Files:** Modify `app/models.py`; Create `migrations/versions/0020_engine_foundations.py`; Test `tests/test_engine_schema.py`.
**Interfaces:** Produces models `EngineControl(key, value jsonb, updated_by, updated_at)`, `EngineSchedule(job pk, days jsonb list[int 0=Mon],
start_time str "HH:MM", end_time str, every_minutes int, tz str, enabled bool)`, `EngineRun(id, job, started_at, finished_at, ok, counters jsonb, error)`,
`EngineCycle(id, start_at, end_at, status, built_at, closed_at)`, `ReminderQueue` and `ReminderAttempt` and `ReminderEvent` with the columns of design
section 12 (`reminder_queue` has `UNIQUE(cycle_id, group_key, kind)`), switch `wave4.reminders` mode `n8n`, control rows `kill_all`, `kill_voice`
(`{"on": false}`), and one `pause.<channel>` row per channel (`{"on": false}`).
- [ ] Step 1: write `test_engine_schema.py::test_tables_exist_with_seed` (tables listed above exist; `wave4.reminders` is `n8n`; `kill_all` and
  `kill_voice` `on` false; five `pause.*` rows; unique constraint rejects a duplicate `(cycle_id, group_key, kind)`) and `test_downgrade_removes_them`.
- [ ] Step 2: run `pytest tests/test_engine_schema.py` Expected: FAIL (no such table).
- [ ] Step 3: add the models and migration (`down_revision = "0019"`; downgrade drops tables in reverse order and deletes the switch).
- [ ] Step 4: update `tests/conftest.py` truncate list (engine_runs, engine_cycles, reminder_events, reminder_attempts, reminder_queue) and reset
  `engine_controls` values to `{"on": false}`; update head to "0020" and switch count 15. Run `pytest tests/test_engine_schema.py tests/test_tools.py tests/test_api.py` Expected: PASS.
- [ ] Step 5: commit `feat(engine): tables and seed (migration 0020)`.

### Task 2: Kill switch state (control.py)
**Files:** Create `app/engine/control.py`; Test `tests/test_engine_control.py`.
**Interfaces:** Produces `def kill_state(session) -> dict[str, bool]` (keys `all`, `voice`, and each channel name; raises `ControlUnreadable` on a DB error or a
missing/invalid seed row), `def set_control(session, *, key: str, on: bool, reason: str, actor: str) -> None` (valid keys: `kill_all`, `kill_voice`,
`pause.<channel>`; unknown key raises `ValueError`; writes `audit_log` action `engine.control` with `{key, on, reason}`; reason required, 1-300 chars; commits).
- [ ] Step 1: tests: default state all false; set `kill_all` on then state shows `all` true and an audit row with actor and reason; empty reason rejected;
  unknown key rejected; deleting the `kill_all` row makes `kill_state` raise `ControlUnreadable`.
- [ ] Step 2: run them. Expected: FAIL (module missing).
- [ ] Step 3: implement over `EngineControl`.
- [ ] Step 4: run. Expected: PASS. Step 5: commit.

### Task 3: The send guard (guard.py)
**Files:** Create `app/engine/guard.py`; Test `tests/test_engine_guard.py`.
**Interfaces:** Consumes `kill_state`, `app.outbound.ensure_allowed`. Produces `class SendBlocked(RuntimeError)` with `.code` in
`{"OUTBOUND_LOCKED","KILL_ALL","KILL_VOICE","CHANNEL_PAUSED","STATE_UNREADABLE"}` and `def check_send(session, channel: str, settings: Settings | None = None) -> None`
that raises `SendBlocked` (never returns when any layer blocks; order: env lock, unreadable state, `kill_all`, `kill_voice` for channel `voice`, `pause.<channel>`).
- [ ] Step 1: tests: env locked -> `OUTBOUND_LOCKED`; env on + clean state -> returns; each kill/pause code; `kill_voice` blocks voice but not sms;
  a DB error (monkeypatch `kill_state` to raise `ControlUnreadable`) -> `STATE_UNREADABLE` even with env on; unknown channel -> `ValueError`.
- [ ] Step 2: run, Expected FAIL. Step 3: implement (map `OutboundDisabled` to `OUTBOUND_LOCKED`). Step 4: PASS. Step 5: commit.

### Task 4: DryRunSender
**Files:** Create `app/engine/dryrun.py`; Test `tests/test_engine_dryrun.py`.
**Interfaces:** Consumes models from Task 1. Produces `class DryRunSender` with `def send(self, session, *, queue_id: int, channel: str, text: str) -> ReminderAttempt`:
writes one `reminder_attempts` row (`outcome="DRY_RUN"`, `dry_run=True`, `provider="dryrun"`, `message_text=text`, `message_hash` sha256 hex of text,
`started_at`/`finished_at` now) and one `reminder_events` row (`event="DRY_RUN_SENT"`, `detail={"channel": channel}`), commits, returns the attempt.
It imports nothing from `app.senders` and makes no network call.
- [ ] Step 1: tests: send writes exactly one attempt and one event with the exact text; a second send with the same text gives a second attempt (the lock is
  the queue's job, slice 2) ; with `socket.socket.connect` and `httpx.Client.send` monkeypatched to raise, `send` still succeeds; source of `dryrun.py` contains no
  `senders`, `httpx`, `requests` or provider hostnames.
- [ ] Step 2: run, FAIL. Step 3: implement. Step 4: PASS. Step 5: commit.

### Task 5: Schedule logic (pure)
**Files:** Create `app/engine/schedule.py`; Test `tests/test_engine_schedule.py`.
**Interfaces:** Produces `@dataclass(frozen=True) class Window(job: str, days: tuple[int, ...], start: str, end: str, every_minutes: int, tz: str)` and
`def is_due(window: Window, now_utc: datetime, last_run_utc: datetime | None) -> bool`: true when `now` (converted to `window.tz`) is on one of `days` (Monday=0),
between `start` and `end` inclusive, and `last_run_utc` is None or at least `every_minutes` earlier. Also `DEFAULT_WINDOWS: tuple[Window, ...]` seeding engine_schedule with
`heartbeat` (every 5 min all days 00:00-23:59) only; later slices add theirs.
- [ ] Step 1: tests: Wednesday 00:00 Manila (Tuesday 16:00 UTC) is due for a Wed window starting 00:00; Tuesday 23:59 Manila is not; 11:59 vs 12:00 for a 12:00-18:00 window;
  18:00 inclusive, 18:01 not; `every_minutes=3` due at +3, not at +2; naive datetime rejected with `ValueError`.
- [ ] Step 2: run FAIL. Step 3: implement with `zoneinfo`. Step 4: PASS. Step 5: commit.

### Task 6: Scheduler with leader lock and job records
**Files:** Create `app/engine/scheduler.py`; Modify `app/config.py` (`engine_scheduler_enabled: bool = False`), `app/main.py` (start `scheduler.loop()` only when enabled);
Test `tests/test_engine_scheduler.py`.
**Interfaces:** Consumes `is_due`, `EngineSchedule`, `EngineRun`. Produces `JOBS: dict[str, Callable[[Session], dict]]` (registry; `heartbeat` returns `{}`),
`def tick(session, now_utc: datetime) -> list[str]` (runs each enabled due job, records one `engine_runs` row per run with `ok`, `counters`, `error` (exception text, truncated 500);
a raising job is recorded `ok=false` and the others still run; returns names run), `def try_leader(session) -> bool` (`pg_try_advisory_lock(7420001)` on the session's connection)
and `async def loop(interval_seconds: float = 30)` that calls `tick` only while `try_leader` holds. The scheduler never sends; jobs that send must call `guard.check_send` themselves.
- [ ] Step 1: tests: heartbeat due at first tick, not at next tick 1 minute later, due again after 5; a job that raises is recorded `ok=false` with its error and the next job still runs;
  `try_leader` true for the first session and false for a second concurrent session, true again after the first releases; `engine_scheduler_enabled` false means the app starts no task.
- [ ] Step 2: run FAIL. Step 3: implement (seed `engine_schedule` rows from `DEFAULT_WINDOWS` in the migration or on first tick if absent). Step 4: PASS. Step 5: commit.

### Task 7: Engine API and safety tests
**Files:** Create `app/api/engine.py`; Modify `app/main.py` (include router), `tests/test_outbound_lock.py` (engine package must contain no provider URLs; unchanged forbidden list applies to `app/engine`);
Test `tests/test_engine_api.py`.
**Interfaces:** Produces `GET /v1/engine/status` -> `{"mode": <wave4.reminders mode>, "outbound_enabled": bool, "kill": {"all","voice","paused":[channels]}, "blocked": bool, "blocked_by": [codes],
"scheduler": {"enabled": bool, "last_runs": {job: iso|null}}}` and `POST /v1/engine/kill-switch` body `{"key": "all"|"voice"|<channel>, "on": bool, "reason": str}` -> `{"ok": true, "kill": {...}}`
(maps `all`->`kill_all`, `voice`->`kill_voice`, channel->`pause.<channel>`; 422 on empty reason; 400 `X-Acting-User` missing; 401 without key).
- [ ] Step 1: tests: status shows `blocked` true with `OUTBOUND_LOCKED` in the default test environment; turning `all` on adds `KILL_ALL`, writes an audit row, and turning it off removes it;
  empty reason 422; no key 401; no actor 400; unreadable control rows give `blocked` true with `STATE_UNREADABLE` and HTTP 200.
- [ ] Step 2: run FAIL. Step 3: implement. Step 4: run the whole suite (`pytest`) and `ruff check . && ruff format --check .` Expected: all pass, no skips (`-rs`).
- [ ] Step 5: update `core/README.md` or `core/docs/cutover.md` with a short "engine foundations" note (kill switch, scheduler flag `ENGINE_SCHEDULER_ENABLED`, still locked). Commit and push `core-backend`.
