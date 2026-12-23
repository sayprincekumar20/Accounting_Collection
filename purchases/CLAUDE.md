# Purchases: status, rules and plan

Read this before working on Purchases. It records what is built, what is left and the plan.
Repository-wide rules are in `/AGENTS.md`, and how to run the service is in `purchases/README.md`. The full design
(spec v4) is the project doc `claude/purchases-module-design.md`.

Last updated: 23 Dec 2026 (draft bills, step 1).

## Goal

Copy Zoho Books' Purchases module into the Finance Hub (https://accounting.rareglobalfood.com) so the accounts team
can move over without confusion: the same pages, columns, layout and behaviour as Zoho Books.

- **Final goal:** the same architecture, UI and functionality as Zoho Books Purchases, running in our own app.
- **Step 1 (23 Dec 2026):** New Bill and Edit Bill for **draft** bills, saved in Zoho Books (rule 1). Off until turned on.
- **Phase 1 (now):** a read-only copy of Zoho Books, synced into our own Postgres (`purchases_db`).
- **Phase 2 (later, needs an accounting decision):** create and approve Purchases documents in the app itself
  (POs, approvals, receives, bills, payment tracking, audit history), stored only in our Postgres.
- **Phase 3 (later):** personal logins and roles for the accounts team.

Modules, in Zoho's order: Vendors, Expenses, Recurring Expenses, Purchase Orders, Purchase Receives, Bills,
Recurring Bills, Payments Made, Vendor Credits.

## Hard rules (owner's decisions; do not change without Prince's explicit approval)

1. **Never write to Zoho Books, except draft bills.** Prince approved one exception on 23 Dec 2026 (step 1): create a
   bill as a draft, and edit a bill that is still a draft. Everything else stays forbidden until Prince approves it
   explicitly: submit, approve, pay, void, delete, editing a bill that is not a draft, every other module, settings.
   - Only `app/zoho_bill_writer.py` can write, with two requests: POST bills and PUT bills/<id>. It has its own Zoho key
     (`ZOHO_BILLS_REFRESH_TOKEN`, scopes bills.CREATE and bills.UPDATE only). `app/zoho_books.py` stays GET-only.
   - Only a person pressing Save starts a write: no automatic, scheduled or webhook write.
   - For now the shared **admin** login saves (Prince, 23 Dec, until roles are built); its audit lines say "Admin (shared
     login)", not which person. The AR and Sales logins cannot. Personal logins (`DASHBOARD_EMPLOYEES`) work but are optional.
   - Every save is in `pur_audit_log` (employee, time, action, changes) and in `pur_bill_writes` (safe retries).
   - A test fails if any other Zoho write appears (`tests/test_bill_writes.py`).
2. **Keep Zoho API use low.** Webhooks first. No daytime scheduled pulls: one nightly catch-up and a weekly
   deletion check only. Every Zoho call goes through the shared gate (`app/zoho_gate.py`). Purchases makes no
   Zoho call if the gate is down.
3. **Mask vendor bank numbers.** Store only the last 4 digits (`scrub()`, `account_number_last4`). They must never
   appear in the API, exports, PDFs or logs.
4. **Separate service.** `rgf-purchases` has its own `purchases_db`. It has no access to rgf-core's database and
   no public domain: the dashboard calls it over the Docker network.
5. **The UI copies Zoho Books.** Use the same columns, labels, views, status words and order as Rare Global Food's
   Zoho Books (`src/lib/purchases-modules.ts`). Check `docs/zoho-bills-reference.md` and Zoho before changing a page.
6. New tables or columns go in an Alembic migration and in `core/docs/DATABASE.md`.

## Saving a draft bill (`app/bill_save.py`, step 1)

1. One save at a time (Postgres advisory lock), then the save is written to `pur_bill_writes` **before** Zoho is called.
2. New: our copy and Zoho are asked whether the vendor already has this bill number. Edit: the bill is read fresh from
   Zoho; it must be a draft and unchanged since the form was opened, otherwise nothing is sent.
3. The bill Zoho answers with is saved in `purchases_db` together with the audit line. Fields Zoho did not take over as
   typed are named to the person (its API does not document withholding or the posting date).
4. No clear answer (timeout, 5xx, crash): the next Save looks in Zoho first and never sends blindly.
5. **Zoho's API has no "draft" setting for a new bill.** The answer is checked: anything but a draft locks all saving
   until a person looks (`python -m app.tools.bill_writes status`, then `unlock --by NAME`).
6. A new bill uses 2 Zoho calls, an edit 2 (essential, shared gate, day budget), plus a sign-in about once an hour.

Left to Zoho for now: foreign currency, discounts, landed cost, reverse charge, retention, batches/serials, section
titles, file uploads, warehouse and price list. A draft that has one of these is not editable here, so nothing is lost.

## Architecture (built)

```
Zoho Books ──(Workflow Rule webhook)──> Finance Hub /v1/webhooks/zoho-books?module=<m>
                                         └─ forwards to rgf-purchases /v1/purchases/webhooks/zoho-books
                                              └─ pur_events queue ─> worker reads the one record (GET) ─> purchases_db
Zoho Books <──(GET only, via shared gate)── import CLI / worker
Finance Hub pages /purchases/<module> ──> /api/purchases (dashboard) ──> rgf-purchases read API (no Zoho calls)
```

- **Service:** `purchases/` FastAPI + Postgres 16. Dokploy Compose `rgf-purchases`
  (`purchases/docker-compose.production.yml`, watch path `purchases/**`, alias `rgf-purchases-prod-api:8000`).
- **Database:** Dokploy Postgres `rgf-purchases-db`: database `purchases_db` (user `purchases`), plus database
  `zoho_gate` (user `zoho_gate`) for the shared rate limiter.
- **Shared Zoho gate:** tables `zoho_budget` and `zoho_limits`. Limits: Collections 60/min, Purchases 30/min
  (org 90/min); Purchases 800/day (500 routine + 300 essential). Routine calls stop at 85% of the org's daily limit.
  `core/app/zoho_gate.py` and `purchases/app/zoho_gate.py` must stay identical (a test checks this).
- **Sync:**
  - The import resumes page by page from a checkpoint.
  - Records are upserted only when Zoho's copy is newer, and the detail call is skipped when nothing changed.
  - `--since` imports newest first.
  - `remap` rebuilds columns from the stored `raw` JSON with no Zoho calls.
- **Webhooks:**
  - A request is accepted if it has the token header or a valid Zoho HMAC signature (`ZOHO_WEBHOOK_SECRETS`).
  - Events are deduplicated.
  - The worker waits 60 s for changes to settle. A Default Payload (whole record, lines included) is saved as sent,
    with no API call; otherwise the record is read once from Zoho.
  - Payments and vendor credits also re-read the bills they touch.
  - A 404 from Zoho marks the record `deleted_in_zoho`.
  - Retries back off at 1m/5m/30m/2h/6h, then the event is marked `failed`.
- **Read API:** `/v1/purchases/{module}`, `/{module}/{id}`, `/summary/bills`, `/vendors/{id}/transactions`,
  `/sync/status`.
- **Dashboard:**
  - `src/routes/purchases.$module.tsx` has the Zoho-style list, split view, document card and vendor
    Overview/Transactions.
  - `src/routes/purchases.sync.tsx` is the Sync status page (same data as `python -m app.tools.sync status`, and more).
  - The left menu nests the nine pages under Purchases, then Sync status. The arrow opens and closes the list, and the menu
    collapses to icons with the Purchases pages on hover.

## Done

| PR | What |
| --- | --- |
| #145 | Shared Postgres Zoho gate for rgf-core and rgf-purchases |
| #146-#147 | `purchases/` service, 25 tables, Dokploy compose, DATABASE.md |
| #149-#152 | Import fixes: clean gate errors, payment terms list key, full-page rule + `remap`, vendor TIN (`cf_tin`) |
| #153 | Import of purchase documents (read only) |
| #154 | Read API for the pages (no Zoho calls) |
| #155 | Zoho Workflow Rule webhooks through the Finance Hub proxy |
| #156 | Zoho-style pages for all modules, Purchase Receives |
| #164-#166 | Purchases pages in the left menu, collapsible menu, arrow opens/closes the list |
| #167 | This file |
| #168 | Nightly catch-up and weekly deletion check (`app/sync/scheduled.py`, off until `SCHEDULE_ENABLED=true`); tables fit a 1366 px laptop screen |
| #169 | Scheduled runs keep a 150-call reserve (imports stop before it), resume from their own checkpoint (`sweep_cursor`, migration 0003), confirm each record before marking it deleted; banner on the Purchases pages when a run stopped |
| #170 | Webhooks with Zoho's Default Payload (the whole record) are saved with no API call; webhook bodies up to 2 MB (was 64 KB) |
| #171 | Purchases > Sync status page in the Finance Hub: records per module, import progress, today's Zoho calls per service, webhooks saved vs read, nightly/weekly runs, recent runs |
| #172-#173 | Sync status says "not connected" instead of crashing; Zoho's URL check when saving a webhook is answered OK (GET/HEAD at the Finance Hub, a test POST naming no record at the service: nothing stored); the Finance Hub forwards Purchases webhooks up to 2 MB (was 64 KB) |
| #174 | The last 150 of the day's Purchases calls (`WEBHOOK_RESERVE`) are kept for webhooks: imports and the nightly / weekly runs stop before them (23 Dec: the first nightly run imported 600 vendors and used all 800 by morning) |
| #175 | Zoho's list Export (CSV of the current view, no Zoho calls); on a record: PDF / Print of the document only, Attachments (names and sizes; files open in Zoho), History (created, submitted, approvals, last change; names only), withholding tax under the totals |
| #176 | Purchases pages rebuilt on Zoho's measured Bills page (`docs/zoho-bills-reference.md`); fixes: posting date, due within 30 days, tax-inclusive amounts, overdue/open/unpaid views, vendor names before import |

| Step 1 | New Bill and Edit Bill for draft bills, saved in Zoho Books; named employee logins; audit trail (branch `purchases-23-draft-bills`, migration 0004) |

Live data so far (21 Dec):

- Accounts 455, taxes 6, payment terms 21, currencies 21, items 7,940 (7,907 linked to accounts).
- Vendors: the first 400 are in, with more pages pending.
- The Bills webhook works (14 events processed).
- The Purchases gate is in use.
- The database is about 42 MB.

## Left (Phase 1), in order

1. **Dokploy settings**
   - Set `PURCHASES_URL` and `PURCHASES_API_KEY` on the Finance Hub dashboard (the latter must match the service's
     `SERVICE_API_KEY`).
   - Add `ZOHO_GATE_URL`, `ZOHO_GATE_SERVICE=core` and `ZOHO_GATE_MINUTE_LIMIT=60` to rgf-core. The gate shows no
     `svc:core` usage yet.
2. **Rotate the webhook secret.** It was visible in a screenshot. Put a new 32-character secret in Dokploy
   `ZOHO_WEBHOOK_SECRETS` and in each Zoho webhook.
3. **Finish the vendor import:** `python -m app.tools.sync import vendors --by prince`. It resumes from the
   checkpoint.
4. **Import the documents.** First run `--max-pages 1` for `purchase_orders` and `bills` and check the field names
   on the pages. Then run `--since 2026-01-01` for each module. Watch the daily budget, since the import resumes the
   next day.
5. **Workflow Rules in Zoho Books** for the remaining modules, each with **Default Payload** (saves the API call). Bills is done. Still needed: vendors, purchase
   orders, purchase receives, expenses, recurring expenses, recurring bills, payments made, vendor credits. See
   `claude/purchases-zoho-workflow-rules-checklist.md`.
6. **Purchase Receives scope.** If `purchasereceives` returns 401/403, add the read-only
   `ZohoInventory.purchasereceives.READ` scope (or the Books equivalent) to the refresh token.
7. **Turn on the scheduled runs** (built in #168). After the documents are imported, set `SCHEDULE_ENABLED=true` on
   rgf-purchases. Defaults: nightly at 02:00 Manila (vendors, recurring profiles, dated documents back 45 days);
   weekly check on Sunday (all modules; marks records gone from Zoho, documents back 365 days). Try once by hand
   first: `python -m app.tools.sync nightly --by prince --module bills`. Also set `ZOHO_GATE_DAY_LIMIT=800` so the
   150-call reserve for the catch-up applies (`SCHEDULE_RESERVE`).
8. **Backups** for `rgf-purchases-db` (Dokploy backups to S3, or a nightly `pg_dump`). There are none yet.
9. **UI polish.** Tables now fit a 1366 px screen (#168). Compare each page with the Zoho screenshots once real
   documents are imported.
10. **Turn on draft bills** (README > Draft bills): the second Zoho key, `BILL_WRITES_ENABLED=true`, then
    one small test bill together with accounting. Steps 2 (Submit for Approval) and 3 (Record Payment) are not approved.
11. **Accounts team check.** Walk through each page with the team against Zoho and fix the differences.

## Plan after Phase 1 (needs Prince's go-ahead)

- **Phase 2: work in the app.**
  - Create, approve and receive POs, record bills and track payments in `purchases_db` only, with `source='app'`
    and an audit log (`pur_audit_log`).
  - The accounting side (how app documents reach the books) must be decided first. Writing to Zoho needs
    Prince's approval per step (rule 1).
- **Phase 3: logins and roles** for the accounts team: who can create, approve and view.
- **Later:** PDFs/exports in Zoho's format (bank numbers masked), reports.

## Checks before every commit

- Purchases: `cd purchases && ruff check . && ruff format --check . && python -m pytest` (needs Postgres; 148 tests).
- Dashboard: `npm run lint && npm run typecheck && npm test && npm run build`.
- Commit as `prince kumar <142137873+sayprincekumar20@users.noreply.github.com>`, one branch and PR per step
  (`purchases-<n>-<topic>`).
