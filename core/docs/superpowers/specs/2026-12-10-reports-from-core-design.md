# Reports from the core: batch, daily and weekly (design)

Approved by Prince on 2026-12-10. Status: to build.

## Why
n8n is retired. The dashboard's Reports still read n8n-shaped tables (batches, client copies, weekly remarks are read from
n8n's data tables that the core mirrors into). When the n8n key is removed those reports go stale or break. Reports must
come only from what the AR team approved (by hand or through the AI assistant) and from what the engine really did.

## Goals
- Batch report: per approval batch, what happened to its clients and ONLY the invoices saved with the approval (PR #64 rule).
- Daily report: one Manila day (00:00-23:59), what happened that day.
- Weekly report: Monday 00:00 to Sunday 23:59 Manila, what happened that week (activity-based: a client is in a week when
  something happened to it that week, whenever it was approved; one batch can appear in two weeks).
- Every report downloadable as Excel from the Reports page.
- No n8n read anywhere in reporting, so the n8n key can be deleted.

## Non-goals
- No Google Sheets output (the old n8n sheets stay listed in an archive section).
- No change to the engine's cycle (Wed 00:00 to next Wed 00:00); the report week is only a counting window.
- Reports never write to Zoho and never send anything.

## Anti-goals
- A report that counts an invoice the AR team did not approve.
- Figures that disagree between the daily, weekly and batch views for the same events.

## Approaches
- A (chosen): the core computes each report from its own tables (`/v1/reports/...`); the dashboard renders and builds the
  Excel files with its existing xlsx writer. One source of truth, removes the n8n reads.
- B (rejected): keep computing in the dashboard from the compat (n8n-shaped) tables. Faster, but keeps the n8n shapes and
  the n8n-only tables (batches, weekly remarks).

## Definitions (shared by all three reports)
Window = [start, end) in Asia/Manila. Events counted by their own timestamp:
- Approvals: `approval_batches.approved_at` (batches, clients, approved invoices, approved amount).
- Texts: `reminder_attempts` (not dry run) for TEXT rows, by channel; sent = provider accepted, failed = FAILED;
  fallback = `reminder_events.event == "FALLBACK"`; delivered = `DELIVERED` receipts.
- Calls: voice `reminder_attempts` started; picked up = `CALL_CONNECTED` event; not reached = `CALL_NOT_REACHED`.
- Replies: `client_messages` direction `in`, by channel (source not `try_reply`).
- Promises: `promises.created_at` (exclude `cancelled`), with promise date and reason.
- Escalations: opened = `escalations.created_at`, resolved = `resolved_at`.
- Collected: an approved invoice whose live `invoices.balance` dropped. Dated by Zoho's `last_payment_date` in `invoices.raw`
  when present, otherwise by `invoices.updated_at`. Amount = balance at approval minus balance now (never below 0).
  Only invoices saved with some approval batch count.
- Test data: `try_reply` runs are excluded; the ZOHO FORM TEST ACCOUNT is included but marked.

## Reports
1. Batch (`GET /v1/reports/batches`, `GET /v1/reports/batches/{batch_id}`): today's two sheets (Report with the 22 AR
   columns + batch columns, Clients) computed in the core; invoice rows only from the batch's saved invoices.
2. Daily (`GET /v1/reports/daily?date=YYYY-MM-DD`): summary figures + a time-ordered list of actions (time, client, what).
3. Weekly (`GET /v1/reports/weekly?week=YYYY-MM-DD`, any day of the week; normalised to its Monday): Excel sheets
   Summary (this week vs last week), Day by day (Mon-Sun rows), Clients (each client with activity: batch, texts, calls,
   picked up, replies, promise, escalation, balance at approval, now, collected), AR invoices (22 AR columns, approved
   invoices only, with "remarks from last week").
- Weekly remarks move into the core: a `weekly_remarks` table (client, invoice number, week Monday, remarks), written when a
  weekly report is generated, read as "remarks from last week". The old n8n remarks are carried in once (from `n8n_rows`).

## Dashboard
Reports page: tabs Batches / Daily (date picker) / Weekly (Mon-Sun picker), each with a download button. The old
"AR reports" and "Daily run log" move to an "Archive (n8n)" section. Contact Approvals' batch download uses the core.

## Left to the builder
Exact column order beyond the 22 AR columns, layout of the tabs, how many past weeks the picker offers, and response shapes.
