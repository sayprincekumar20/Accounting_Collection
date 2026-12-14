# RGF Core

> **n8n is retired (14 Dec 2026).** Everything below that mentions n8n tables, webhooks, shadow mode or the import and
> parity tools is history: the backend and the dashboard no longer call n8n, and those tools were removed.


The backend that replaces the n8n workflows step by step. Design: "Replacing n8n with a FastAPI Backend, Draft
Design v2". **Nothing in this folder is deployed.** It goes live only wave by wave, each with the owner's
explicit permission, and every wave has a switch to go back to n8n.

## What exists (phase 1: foundation)

| Part | Where |
| --- | --- |
| FastAPI app, health checks (`/health/live`, `/health/ready`) | `app/main.py`, `app/api/health.py` |
| Service key (dashboard server to backend) and acting name (the name chosen at sign-in) | `app/security.py` |
| Audit log of every change (who, what, when) | `app/audit.py`, `app/api/audit.py` |
| Per-wave switches `n8n` / `shadow` / `core` (all start on `n8n`) | `app/api/switches.py` |
| PostgreSQL schema and migrations | `app/models.py`, `migrations/` |
| Read-only import of the n8n data tables into `n8n_rows` | `app/tools/import_n8n.py` |
| Business rules ported from the dashboard (same results, tested): live overdue status, invoice selection, contact checks, client groups (Overdue, Current only, Other accounts, Not contacted: 5+ branches), weekly cycle | `app/domain/` |
| Parity check against the dashboard's TypeScript loader | `app/tools/parity.py` |

Customer status (Active / Inactive in Zoho CRM) is not a group: an Inactive customer with an open balance is still
reminded.

## Wave 1: Contact Approvals (built, not switched on)

`POST /v1/approvals` does what n8n workflow 28 does today, on the same input and with byte-identical results
(checked against the real workflow on the test account): one approval per company, one batch per action, the invoice
selection (unticked invoices out of the sent data, all restored when an approval is removed).

- The acting name (`X-Acting-User`) is stamped on the approval, the batch and the audit line.
- It records the approval here (`approvals`, `approval_batches`, `audit_log`) and writes the same rows into n8n's data
  tables through n8n's data API, so n8n's senders keep working unchanged. No workflow execution is used.
- The new statement PDFs are requested with ONE call to the n8n webhook `batch-regenerate-pdf`
  (workflow `35_Batch_Regenerate_Statement_PDFs`, built but unpublished until the switch goes to `core`).
- It follows the switch `wave1.approvals`: on `n8n` a real approval is refused (409); `dry_run: true` always
  works and changes nothing (shadow mode); on `core` the backend does it.
- If writing to n8n's tables fails after the approval was saved here, the answer is 502 with `saved_in_backend`.

The dashboard routes the Contact Approvals screen and the AI assistant through the same switch
(`src/lib/approvals-engine.ts`). Without `CORE_URL` and `CORE_API_KEY` it behaves exactly as before. If the backend is
down or its switch is not on `core`, n8n takes over.

Switch a wave: `PUT /v1/switches/wave1.approvals` with `{"mode": "shadow"}` or `{"mode": "core"}` (and
`"n8n"` to go back), with `X-API-Key` and `X-Acting-User`.

## Wave 1, slice 2: escalation status and issue history (built, not switched on)

Data only. `POST /v1/escalations/status` does what n8n workflow 27 does (status, who handled it, when, the note) and
`POST /v1/issues/events` what workflow 33 does (one history line: diagnosis, action, status, resolution, note);
`GET /v1/issues/history` reads them back. Results are identical to the real workflows (checked on the test
account). History lines are stored here and mirrored to n8n's `issue_log` table; the status is written to n8n's
`escalations` row (n8n still creates those rows until waves 3 and 4) and recorded in the audit log.

The switch is `wave1.escalations`. The Escalations screen and the AI assistant's status and history helpers both go
through `src/lib/issues-engine.ts`.

## Wave 1, slice 3: assistant audit log and browser errors (built, not switched on)

Data only. `POST /v1/dashboard-log` stores one line the way n8n workflow 24_Dashboard_Log does (nine columns, same
cuts to length; identical to the real workflow, checked on a test row) and mirrors it to n8n's `assistant_audit_log`
table; `GET /v1/dashboard-log` lists recent lines. Switch: `wave1.logs`. Every assistant action and every browser
error report goes through `src/lib/logs-engine.ts`; today each one costs an n8n execution, so moving it saves
executions. A line stored here but not copied to n8n is never logged a second time.

## Wave 2, slice 1: statement preview and confirmation (built, not switched on)

`POST /v1/statements/preview` draws the statement as the client would receive it (ticked invoices only, PREVIEW
watermark, nothing saved); `POST /v1/statements/confirm` stores the final PDF as a numbered version (every version
kept) and records who confirmed it; the confirmation must carry the hash of the preview that was looked at, so the team
confirms exactly what they saw. Content and look follow n8n's "Generate Statement PDF" (checked against the real
statement of the test account). Files live on a Docker volume (`STATEMENTS_DIR`). Switch: `wave2.statements`
(preview in shadow and core, confirm in core). The Contact Approvals screen shows Preview / Confirm buttons only when
the switch is not on n8n. Nothing sends anything: the live senders (n8n) do not yet use or require the confirmed
PDF; that comes with the channel waves, or earlier with an n8n change the owner approves.

## The outbound lock

This backend **cannot send a message or place a call**. `OUTBOUND_ENABLED` is off by default, and every module that
can reach a client must call `app.outbound.ensure_allowed(channel)` first. A test also fails if sending code
appears anywhere in `app/` without that being a deliberate change. The reminder composer and the contact and call
commands (switches `wave1.reminders` and `wave1.contact_commands`) stay on n8n until the owner allows outbound.

## Staging on Dokploy

`docker-compose.dokploy.yml` deploys the backend with the outbound lock fixed off, no public address and an internal
database. `docs/staging.md` has the steps. Helper tools (run in the `api` container):
`python -m app.tools.preflight` (is it healthy and safe?), `python -m app.tools.switch` (look at / move the switches;
moving to core needs `--confirm-live`), `python -m app.tools.shadow_report` (what the backend worked out in shadow mode).

## Run the tests

Needs a PostgreSQL. Default test database: `postgresql+psycopg://rgf:rgf@localhost:5432/rgf_core_test`
(override with `TEST_DATABASE_URL`).

```
cd core
python -m venv .venv && . .venv/bin/activate
pip install -e ".[dev]"
ruff check . && ruff format --check .
python -m pytest
```

The tests create the schema with the real migrations (downgrade to base, then upgrade), so they also prove the
migrations work.

## Run locally

`docker compose up --build` starts PostgreSQL and the API on http://localhost:8000 (`/docs` lists the endpoints).
Protected endpoints need `X-API-Key` (dev key in `docker-compose.yml`); changes also need `X-Acting-User` (the
dashboard percent-encodes the name).

## Import the n8n tables (read-only)

```
N8N_API_KEY=... python -m app.tools.import_n8n --tables clients,approvals
```

It only sends GET requests to n8n. `GET /v1/groups/summary` then shows the group counts computed from the copy.

## Parity check with the dashboard

Export the n8n `clients` table to a JSON file outside the repository, let the dashboard's `loadApprovalItems` write
one line per client (group, overdue, current, total, branch count), then:

```
python -m app.tools.parity --clients clients.json --ts items.json
```

Exit code 0 means every client has the same group and the same amounts on both sides.
