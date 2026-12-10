# Monday week and preferred days: plan

Spec: core/docs/superpowers/specs/2026-12-10-monday-week-preference-days-design.md

Global constraints: Manila time; week = Monday 00:00; weekend approvals count for the next week; sending Mon-Fri;
outbound lock untouched; no customer data in tests.

Review focus: approval on Friday after 17:00 (no day left this week); preference Monday approved Tuesday (default Wed-Fri);
two preferred days (earliest remaining); "Any Day"; stored job days on production (migration).

Task 1: week start Monday (core domain/cycle.py, dashboard src/lib/cycle.ts, batch-report cycleEnd) + weekend approvals count
for the next week (queue builder, approval scope, dashboard approval status).
Task 2: planned day: pure planned_day(schedule, approved_at, week_start) -> date | None; queue rows store it (migration 0027
adds reminder_queue.planned_day and updates engine_schedule days); rows wait (WAITING_SCHEDULE) until it; calls Mon-Fri.
Task 3: queue API returns planned_day and planned_by; /v1/engine/plan gives the day-by-day plan.
Task 4: Queue page column + plan panel.
