# RGF Purchases

Private service behind the Finance Hub (accounting.rareglobalfood.com) for the **Purchases** menu. Design:
project doc `claude/purchases-module-design.md` (v4). Tables: `core/docs/DATABASE.md` (approved in PR #146).

**Phase 1: a read-only copy of Zoho Books Purchases.** Zoho Books is never changed by this service: the Zoho client
(`app/zoho_books.py`) only reads an allowed list of Purchases paths, and tests fail if any other request appears.

| Part | Where | Status |
| --- | --- | --- |
| Tables (25) and migration | `app/models.py`, `migrations/versions/0001_*` | built |
| Read-only Zoho Books client, through the shared Zoho gate | `app/zoho_books.py`, `app/gate.py` | built |
| Shared gate (copy of `core/app/zoho_gate.py`, kept identical by a test) | `app/zoho_gate.py` | built |
| Health, sync status | `/health/live`, `/health/ready`, `GET /v1/purchases/sync/status` | built |
| Import of reference data and vendors (resumable, idempotent, newer-wins, bank numbers masked) | `app/sync/`, `app/tools/sync.py` | built |
| Import of the document modules: purchase orders, bills, payments made, vendor credits, expenses, recurring expenses and bills (lines, bill to PO links, payment and credit allocations) | `app/sync/documents.py` | built |
| Read API for the pages | `app/api/records.py` | built |
| Zoho Workflow Rule webhooks: receiver, queue, worker (one read per record, payments/credits refresh their bills, back-off) | `app/api/webhooks.py`, `app/sync/events.py`, `app/sync/worker.py` | built |
| Nightly / weekly runs, pages | | next steps |

## Settings (Dokploy > Environment)

| Variable | Value |
| --- | --- |
| `DATABASE_URL` | `postgresql+psycopg://purchases:<password>@project-rgfpurchasesdb-vncedm:5432/purchases_db` |
| `ZOHO_GATE_URL` | `postgresql+psycopg://zoho_gate:<password>@project-rgfpurchasesdb-vncedm:5432/zoho_gate` |
| `SERVICE_API_KEY` | a new long random key (the Finance Hub server will send it) |
| `ZOHO_GATE_SERVICE` / `ZOHO_GATE_MINUTE_LIMIT` / `ZOHO_GATE_DAY_LIMIT` | `purchases` / `30` / `800` (defaults) |
| `ZOHO_CLIENT_ID`, `ZOHO_CLIENT_SECRET`, `ZOHO_REFRESH_TOKEN` | a NEW Zoho Self Client made only for Purchases, READ scopes only (below) |
| `ZOHO_ORG_ID` | `826683343` (default) |

Zoho scopes (read only): `ZohoBooks.contacts.READ,ZohoBooks.settings.READ,ZohoBooks.accountants.READ,ZohoBooks.purchaseorders.READ,ZohoBooks.bills.READ,ZohoBooks.expenses.READ,ZohoBooks.vendorpayments.READ,ZohoBooks.debitnotes.READ`
(check the exact names in the Zoho API console when generating the code).

## Running the import (Dokploy > rgf-purchases > api container > Open Terminal)

```
python -m app.tools.sync import accounts --by "YOUR NAME" --max-pages 1   # a small first try
python -m app.tools.sync import reference --by "YOUR NAME"                # accounts, taxes, terms, currencies, items, vendors
python -m app.tools.sync import bills --by "YOUR NAME" --since 2026-01-01   # newest first, stop at that date
python -m app.tools.sync import documents --by "YOUR NAME"                # all document modules, in order
python -m app.tools.sync remap vendor_payments --by "YOUR NAME"           # rebuild links from stored data, 0 calls
python -m app.tools.sync status                                           # today's Zoho calls (shared gate)
```

Each line printed is one module: `status` is `done`, `paused` (stopped by `--max-pages` or the day's routine budget:
run it again later, it continues where it stopped) or `failed` (see `errors`; run it again after fixing).
Vendors and every document cost one extra Zoho call each (contacts, lines and allocations come from the detail).
A re-run skips the detail call for anything already stored at the same version. Import order: purchase orders,
bills, then payments made and vendor credits (they point to bills); `remap` fixes links if the order was different.
`GET /v1/purchases/sync/status` shows the same per module.

## Webhooks from Zoho Books (Workflow Rules)

Zoho calls `https://accounting.rareglobalfood.com/v1/webhooks/zoho-books?module=<module>`; the Finance Hub passes it
to this service (`PURCHASES_URL` on the dashboard). It is queued and answered at once; about a minute later the worker
saves it. With Zoho's **Default Payload** (the whole record, lines included: use it on every rule) the record is saved
as Zoho sent it, with **no Zoho API call**. A small or partial body is only a signal: the record is then read from
Zoho (one call, essential budget). Payments and vendor credits still re-read the bills they touch. Bodies up to 2 MB.

Settings here: `ZOHO_WEBHOOK_SECRETS` (one or two comma-separated secrets, letters and digits, 12-50 characters) and
`EVENTS_WORKER_ENABLED=true`. On the dashboard: `PURCHASES_URL=http://rgf-purchases-prod-api:8000`.

`module` values: vendors, items, purchase_orders, bills, vendor_payments, vendor_credits, expenses,
recurring_expenses, recurring_bills. The body may be Zoho's Default Payload or `id` + `modified` parameters.
Each webhook carries the header `x-purchases-webhook-token: <secret>` (or Zoho's own signature with the same secret).
`python -m app.tools.sync events` processes the queue once by hand; `GET /v1/purchases/sync/status` shows it.

## Scheduled runs (nightly catch-up, weekly check)

Turn on with `SCHEDULE_ENABLED=true` (the api container looks every 5 minutes; runs only start between
`NIGHTLY_HOUR` and `NIGHTLY_HOUR` + 4 h, Manila time). Both read Zoho only and use the routine budget; a used-up
budget stops the night and the next night continues. Neither touches the import checkpoint.

- **Nightly** (default 02:00): vendors and recurring profiles (whole list) and the dated documents back to
  `CATCHUP_DAYS` (45). Only changed records get a detail call, so a quiet night costs a few list calls per module.
- **Weekly** (`WEEKLY_DAY`, default 6 = Sunday): every module, the reference lists too. Also marks records that are
  no longer in Zoho as deleted (dated documents back to `DELETION_CHECK_DAYS`, 365). Nothing is marked unless the
  whole list was read, and nothing when more than 10% (at least 20) would go at once: that is reported instead.

If a run is stopped by the daily budget, it keeps its own checkpoint (`sweep_cursor`) and the next night continues
from that page. Before the weekly check marks a record deleted, it reads that record on its own: only "does not
exist" marks it. The last `WEBHOOK_RESERVE` (150) of today's Purchases calls
(`ZOHO_GATE_DAY_LIMIT`) are only for webhooks: imports and the nightly / weekly runs stop before them. Imports by hand
also leave `SCHEDULE_RESERVE` (150) for the catch-up, so they stop at 500 of 800. A stopped run shows as a banner on the
Finance Hub's Purchases pages (`schedule.attention` in the sync status).

By hand: `python -m app.tools.sync nightly --by NAME [--module bills]` and
`python -m app.tools.sync weekly --by NAME [--module bills]`. Results: `GET /v1/purchases/sync/status`
(`last_pull_at`, `last_weekly_check_at`, recent runs with `deleted`).

## Checks

`cd purchases && ruff check . && ruff format --check . && python -m pytest` (needs PostgreSQL with a
`purchases_test` and a `zoho_gate_test` database, as in `core/README.md`).
