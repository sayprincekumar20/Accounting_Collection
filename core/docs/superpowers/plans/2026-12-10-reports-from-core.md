# Reports from the core: implementation plan

> For agentic workers: REQUIRED SUB-SKILL: superpowers:executing-plans. Steps use checkbox syntax.

**Goal:** batch, daily and weekly (Mon-Sun) reports built only from core data, downloadable as Excel.
**Architecture:** the core serves report data (`/v1/reports/...`, `/v1/compat/tables/approval_batches|weekly_remarks`);
the dashboard renders and writes the Excel files with its xlsx writer.
**Spec:** core/docs/superpowers/specs/2026-12-10-reports-from-core-design.md

Ruling (2026-12-10): the batch report keeps its tested TypeScript formatting (src/lib/batch-report.ts, PR #64); only its two
remaining n8n inputs (approval batches, weekly remarks) move to the core. Cost if wrong: report logic lives in two languages.
Ruling (Task 3): the weekly AR invoice sheet also reuses the tested TypeScript 22-column builder (fed with the week's clients
and their latest approval); the core stores the remarks (POST /v1/reports/weekly/remarks). Same cost as above.

## Global constraints
- Manila time (Asia/Manila) for every window; week = Monday 00:00 to next Monday 00:00.
- Only invoices saved with an approval batch count; `try_reply` messages never count; dry-run attempts never count.
- Read-only: reports never write to Zoho and never send. No customer data in tests or docs.
- Checks: core `ruff check . && ruff format --check . && pytest`; dashboard lint/typecheck/test/build.

## Review focus
1. A client approved twice in one week: counted once per client, both batches listed.
2. An approved invoice paid with no `last_payment_date` in raw: dated by `updated_at`.
3. A week spanning two engine cycles (Mon/Tue vs Wed-Sun): events counted by their own time only.
4. Empty day/week: every figure 0, no error.
5. The test account appears marked, not hidden.

### Task 1: batches and weekly remarks from the core
Files: core/app/models.py (WeeklyRemark), core/migrations/versions/0026_weekly_remarks.py, core/app/api/compat.py,
core/app/domain/compat_rows.py, core/app/tools/import_n8n_history.py, src/lib/n8n-datatable.ts, tests.
- compat `approval_batches` returns the n8n row shape from `ApprovalBatch` (clients_json as JSON text).
- compat `weekly_remarks` returns `{client_id, invoice_number, as_of, remarks}` from `WeeklyRemark`.
- import_n8n_history carries `weekly_remarks` rows from `n8n_rows` (repeatable).
- dashboard: batches + weekly remarks table ids routed to the core when `wave1.approvals` is core (fallback n8n).

### Task 2: window report in the core
Files: core/app/reports/window.py, core/app/api/reports.py, core/app/main.py (router), tests/test_reports_window.py.
- `window_report(session, start, end) -> dict` with `summary` (approvals, texts by channel sent/failed/fallback/delivered,
  calls placed/picked_up/not_reached, replies by channel, promises, escalations opened/resolved, collected amount and
  invoice count), `actions` (time-ordered), `clients` (per client activity row).
- `GET /v1/reports/daily?date=`, `GET /v1/reports/weekly?week=` (weekly adds `days` (7 summaries) and `previous` summary).

### Task 3: weekly AR invoice rows + remarks kept
Files: core/app/reports/weekly_ar.py, core/app/api/reports.py, tests.
- AR rows (22 AR columns) for approved invoices of the week's clients, with remarks from the latest earlier week.
- `POST /v1/reports/weekly/remarks?week=` stores this week's current remarks (called when the weekly file is downloaded).

### Task 4: dashboard Reports tabs and Excel
Files: src/routes/reports.tsx, src/routes/api/reports-core.ts, src/lib/period-report.ts, tests/period-report.test.ts.
- Tabs Batches / Daily / Weekly with pickers and downloads (xlsx-writer); old sections under "Archive (n8n)".
