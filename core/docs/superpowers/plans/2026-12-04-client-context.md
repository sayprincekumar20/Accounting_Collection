# Client Context (Phase A) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Store client messages, promises and escalations in the backend and give reply agents one read-only context pack per client.

**Architecture:** New tables (Alembic 0014) plus a pure domain module that builds the rolling note and the context pack; a new router `app/api/context.py` exposes write endpoints (agents/n8n) and read endpoints (agents, dashboard). The pack reuses the existing `approved_scope` and `approval_history`. No Zoho writes, no outbound sending.

**Tech Stack:** FastAPI, SQLAlchemy 2, Alembic, PostgreSQL 16, pytest, ruff; dashboard TanStack Start (vitest, tsc).

**Spec:** `core/docs/superpowers/specs/2026-12-04-client-context-design.md` (Phase B, pgvector, is NOT in this plan).

## Global Constraints

- Backend never writes to Zoho; `OUTBOUND_ENABLED` stays false; no message is sent to anyone.
- Routers use `prefix="/v1"` and `dependencies=[Depends(require_service)]`, like `app/api/approvals.py`.
- Cycle logic uses `app.domain.cycle.cycle_start`; times are stored UTC, shown Asia/Manila.
- Escalations live in the dashboard only: no Cliq post anywhere.
- Rolling note max 1200 characters. Context pack: last 10 messages, last 3 cycles of history.
- Every amount in a pack carries an as-of date; an earlier-cycle amount is marked stale.
- Head revision becomes "0014" (update `tests/test_tools.py`); add new tables to the `tests/conftest.py` truncate list.
- Test run requires `pg_ctlcluster 16 main start`; a run with skips does not count as passing.

## Review Focus

- Re-importing the same n8n rows twice: no duplicate messages (unique `channel`+`external_id`).
- Client with no messages, no promise, no approval: context returns empty lists and `note=""`, not an error.
- Promise date in the past or malformed: rejected with 422, nothing stored.
- Unknown `client_id` on write: 404, nothing stored.
- Very long message body (100k chars): stored truncated to 8000 chars, request not rejected with a 500.

---

### Task 1: Tables and migration

**Files:**
- Create: `migrations/versions/0014_client_context.py`
- Modify: `app/models.py` (add `ClientMessage`, `Promise`, `Escalation`, `ClientNote`), `tests/conftest.py`, `tests/test_tools.py`
- Test: `tests/test_context_models.py`

**Interfaces:**
- Produces: models `ClientMessage(id, client_id, company_key, channel, direction, subject, body, external_id, occurred_at, cycle_start, invoice_numbers JSONB, source)` unique on (channel, external_id) where external_id is not null; `Promise(id, client_id, company_key, promise_date date, reason, channel, status, created_at)`; `Escalation(id, ref unique, client_id, company_key, client_name, channel, reason, summary, status, assigned_to, created_at, resolved_at)`; `ClientNote(client_id pk, note, generated_from_message_id, updated_at)`.

- [ ] **Step 1: Write failing tests** `test_duplicate_external_id_rejected`, `test_escalation_ref_unique`, `test_migration_downgrade_upgrade` (upgrade 0014, downgrade 0013, upgrade again leaves tables present).
- [ ] **Step 2: Run** `pytest tests/test_context_models.py -v`; expect FAIL (tables missing).
- [ ] **Step 3: Implement models and migration**; status values as CHECK constraints: promise `open|kept|broken|cancelled`, escalation `open|in_progress|resolved`, direction `in|out`.
- [ ] **Step 4: Update** head revision in `tests/test_tools.py` and the truncate list; run the full suite, expect all pass with 0 skipped DB tests.
- [ ] **Step 5: Commit** `git commit -m "Context tables: messages, promises, escalations, client notes"`.

### Task 2: Domain logic (pure)

**Files:**
- Create: `app/domain/client_context.py`
- Test: `tests/test_domain_client_context.py`

**Interfaces:**
- Produces: `build_note(messages: list[dict], promises: list[dict], escalations: list[dict], *, today: date) -> str` (rule-based, <= 1200 chars; states promises kept/broken counts, open dispute reasons, last contact channel and date); `build_context(*, scope: dict, messages: list[dict], promises: list[dict], escalations: list[dict], history: list[dict], note: str, today: date) -> dict` with keys `scope, reply_context, open_promise, last_messages, history, escalations_open, note, as_of`; `mark_promise_status(promise: dict, *, paid: bool, today: date) -> str` returning `kept|broken|open`.

- [ ] **Step 1: Write failing tests**: `test_note_counts_kept_and_broken_promises`, `test_note_capped_1200_chars`, `test_empty_inputs_give_empty_note`, `test_context_limits_10_messages_3_cycles`, `test_open_promise_is_latest_open_future_one`, `test_promise_past_date_unpaid_is_broken`.
- [ ] **Step 2: Run** and expect FAIL.
- [ ] **Step 3: Implement** the three functions; pure, no DB.
- [ ] **Step 4: Run** and expect PASS; `ruff check`.
- [ ] **Step 5: Commit.**

### Task 3: Write endpoints and service

**Files:**
- Create: `app/services/context.py`, `app/api/context.py`
- Modify: `app/main.py` (register router)
- Test: `tests/test_context_api.py`

**Interfaces:**
- Consumes: models from Task 1, `acting_user` from `app.security`.
- Produces: `POST /v1/clients/{client_id}/messages` body `{channel, direction, subject?, body, external_id?, occurred_at?, invoice_numbers?, source?}` -> 201 `{id, duplicate: bool}`; `POST /v1/promises` body `{client_id, promise_date, reason, channel}` -> 201, 422 on past/malformed date; `POST /v1/escalations` body `{client_id, channel, reason, summary}` -> 201 `{ref}` with ref `<client_id prefix>-YYYYMMDD-HHMMSS`; `PATCH /v1/escalations/{ref}` body `{status?, assigned_to?}`. Client existence checked against clients known to the backend (`build_clients`); unknown -> 404. Each write also calls `app.audit`.

- [ ] **Step 1: Write failing tests** for: message stored; same `external_id` twice returns `duplicate: true` and one row; body of 100k chars truncated to 8000; past promise 422 and no row; unknown client 404; escalation ref format and PATCH resolves with `resolved_at` set; all endpoints 401 without the service key.
- [ ] **Step 2: Run** and expect FAIL.
- [ ] **Step 3: Implement** service functions and router. No outbound call anywhere.
- [ ] **Step 4: Run** full suite; expect PASS.
- [ ] **Step 5: Commit.**

### Task 4: Context and escalation read endpoints

**Files:**
- Modify: `app/api/context.py`
- Test: `tests/test_context_api.py` (extend)

**Interfaces:**
- Consumes: `build_context`, `build_note` (Task 2); `approved_scope` and `_history` from `app/api/approvals.py`.
- Produces: `GET /v1/clients/{client_id}/context` -> dict from `build_context`; refreshes `ClientNote` when a newer message exists. `GET /v1/escalations?status=&limit=` newest first.

- [ ] **Step 1: Write failing tests**: context for a client with 12 messages returns 10 newest; client with nothing returns empty lists and `note == ""`; unapproved invoice is absent from `scope.invoices`; earlier-cycle approval is marked stale; escalation list filters by status.
- [ ] **Step 2: Run** and expect FAIL.
- [ ] **Step 3: Implement** the two GET handlers; compute `today` in Asia/Manila.
- [ ] **Step 4: Run** full suite; expect PASS.
- [ ] **Step 5: Commit.**

### Task 5: n8n history import tool

**Files:**
- Create: `app/tools/import_n8n_history.py`
- Test: `tests/test_import_n8n_history.py`

**Interfaces:**
- Consumes: n8n data tables via the existing `app/n8n_mirror.py` table reader: conversation log `2WtfkEaHiBSzgItW`, reply log `cxjlXPar6JXkQyfJ`, promise history `JyGFOqTqI3QXHJbb`, escalation history `ANfkZZDIrDuC4RjK`. Read-only toward n8n.
- Produces: `python -m app.tools.import_n8n_history [--dry-run]` printing counts per table (read / inserted / duplicates / skipped with reason). `external_id` = `n8n-<table id>-<row id>` so reruns are safe.

- [ ] **Step 1: Write failing tests** using `tests/fakes.py` rows: first run inserts N, second run inserts 0 and reports N duplicates; row with unknown client counted as skipped, not crashed; `--dry-run` writes nothing.
- [ ] **Step 2: Run** and expect FAIL.
- [ ] **Step 3: Implement** mapping n8n columns to the new tables; promises with a past date and no payment become `broken` only if the invoice is still open, otherwise `kept`.
- [ ] **Step 4: Run** and expect PASS. Do NOT run against real n8n in this task.
- [ ] **Step 5: Commit.**

### Task 6: Dashboard Escalations view

**Files:**
- Create: `src/routes/escalations.tsx`, `src/routes/api/escalations-list.ts`, `src/lib/escalations.ts`
- Modify: the sidebar nav file that lists pages (find with `grep -rn "queue" src/components | head`)
- Test: `tests/escalations.test.ts`

**Interfaces:**
- Consumes: `GET /v1/escalations`, `PATCH /v1/escalations/{ref}` through the existing server-side backend proxy pattern used by `src/routes/api/reminder-queue-list.ts`.
- Produces: `groupEscalations(rows): {open, in_progress, resolved}` and `escalationAge(row, now): string`.

- [ ] **Step 1: Write failing tests** for `groupEscalations` and `escalationAge` ("2h", "3d").
- [ ] **Step 2: Run** `npx vitest run tests/escalations.test.ts`; expect FAIL.
- [ ] **Step 3: Implement** helpers, the API route and the page (table: ref, client, channel, reason, age, status, assignee; status change button).
- [ ] **Step 4: Run** `npx vitest run && npx tsc --noEmit && npx prettier --check src tests`; expect clean.
- [ ] **Step 5: Commit and push branch** (push only after all tasks pass).

### Task 7: Agent change draft (document only)

**Files:**
- Create: `docs/superpowers/specs/2026-12-04-n8n-agent-context-change.md`

- [ ] **Step 1: Write** the exact proposed edits to AR_Reply_Agent: add an HTTP tool `get_client_context`; prompt rule "call it first; discuss only `scope.invoices`; outside scope give no chasing and say Accounting will follow up; take balances only from scope/Zoho"; point `record_payment_promise` and `notify_ar_team` at the new POST endpoints; remove the disabled Cliq node. Mark clearly: NOT applied, awaiting Prince's OK.
- [ ] **Step 2: Commit.**

## Self-Review

- Spec coverage: tables (T1), note and pack (T2, T4), endpoints (T3, T4), import (T5), dashboard escalations (T6), agent draft (T7). Phase B excluded by Prince's decision pending image/key.
- Types: `build_context` keys match what T4 returns; `Escalation.ref` format defined once in T3.
