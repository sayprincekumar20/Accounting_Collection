# Reminder engine, slice 2: grouping (who pays) and the queue builder. Implementation plan

> **For agentic workers:** REQUIRED SUB-SKILL: superpowers:executing-plans (inline). Steps use checkbox syntax.

**Goal:** from the Zoho copy the backend already holds, decide for every open invoice who pays (Bill to parent, Account Level), which
contact to use (Accounting, else Primary, else Contacts to Fix), group invoices by payer x mobile number, and write this cycle's
`reminder_queue` rows with the right status and the frozen approved-invoice snapshot. Nothing is sent.

**Architecture:** three pure domain modules (`payer`, `payer_contact`, `engine_groups`) with no database; `engine/source.py` loads the
database into their inputs; `engine/queue_builder.py` applies approvals, rules and schedule and upserts rows; two API endpoints.

**Spec:** `core/docs/superpowers/specs/2026-12-07-reminder-engine-design.md` sections 1, 3, 6, 15 (slice 2).

## Global Constraints
- Read-only towards Zoho; the only Zoho call added is a field-metadata GET. Outbound stays locked; nothing here sends.
- Bill to parent API name is `Bill_to_parent` (checkbox, Zoho CRM Accounts). The read-only connector used in design could not see it, so a
  check tool (`python -m app.tools.check_zoho_fields`) reports whether the backend's own Zoho keys can.
- Group key = `PAYER ACCOUNT NAME (upper) + "___" + 12-digit mobile 639xxxxxxxxx`; no mobile but an email: `+ "___" + email (lower)`;
  neither: `+ "___NOCONTACT"`. Mobile only from the contact's Mobile field. Email-only contacts also appear in Contacts to Fix as `NO_MOBILE`.
- Contact order: Accounting (ties: marked Account Primary Contact first, then most recently modified), else Account Primary Contact, else none.
- Rows: `kind` TEXT and CALL; unique per `(cycle_id, group_key, kind)`; a row that has been claimed, sent or locked is never rebuilt.
- Approval is per invoice: valid when its old company key (the Approve page's key) has `approved` true with `approved_at >= cycle_start`
  and the invoice is not in `excluded_invoices`. Snapshot = approved invoices only, with their pdf/text/call flags from `invoice_plan`.
- 5+ distinct branches: `SKIPPED/PDF_ONLY`. Internal, not Sales Team, JACKSON LIM sales person, no contact: `SKIPPED` with a reason code.
- Channel for a mobile is provisionally `sms` (the Viber/SMS preference rule from n8n is read and added in slice 3); email-only is `email`.
- ruff clean; `pytest` with Postgres (`pg_ctlcluster 16 main start`), no skips.

## Review Focus
- Parent/child loops and a missing parent must end in Contacts to Fix, never an infinite loop or a crash.
- Bill to parent enabled: the branch's own phone must never be used.
- Rebuilding mid-week must not change a row that was already sent, and must not create a second TEXT or CALL row.
- An invoice approved last week (expired) or unticked must not enter the snapshot.
- Same number under two different payers stays two groups.

## File structure
Create `app/domain/payer.py`, `app/domain/payer_contact.py`, `app/domain/engine_groups.py`, `app/engine/source.py`,
`app/engine/queue_builder.py`, `app/tools/check_zoho_fields.py`, `migrations/versions/0021_bill_to_parent.py`.
Modify `app/models.py` (`CrmAccount.bill_to_parent`), `app/zoho_client.py` (field list, `account_field_names`), `app/api/accounts.py`,
`app/api/zoho.py`, `app/api/engine.py`, tests head "0021".

---

### Task 1: Bill_to_parent column, sync and field check
**Interfaces:** Produces `CrmAccount.bill_to_parent: bool | None`; `ZohoClient.account_field_names() -> set[str]` (GET settings/fields?module=Accounts);
`AccountIn.Bill_to_parent: bool | None = None`; `check_zoho_fields.report(names: set[str]) -> dict` with `{"bill_to_parent": bool, "account_level": bool, "missing": [..]}`.
- [ ] Tests (`tests/test_bill_to_parent.py`): importing an account with `Bill_to_parent: true` stores true; absent stores null; Zoho account webhook event stores it;
  `report({"Bill_to_parent","Account_Level"})` is all true, `report({"Account_Level"})` lists `Bill_to_parent` as missing; `ACCOUNT_FIELDS` contains `Bill_to_parent`.
- [ ] Run (FAIL), implement migration 0021 (nullable boolean), model, field list, import, event handler, tool. Run (PASS). Commit.

### Task 2: Who pays (`payer.py`)
**Interfaces:** `@dataclass(frozen=True) Account(id, name, level: str | None, parent_id: str | None, bill_to_parent: bool | None, owner: str | None, collection_schedule: tuple[str, ...])`;
`@dataclass(frozen=True) Payer(payer_id: str | None, chain: tuple[str, ...], issue: str | None)`; `def resolve_payer(account_id: str, accounts: dict[str, Account]) -> Payer`.
Issue codes: `NOT_LINKED` (account id unknown), `STANDALONE_HAS_PARENT`, `NO_PARENT` (Branch/Sub-Parent without parent), `BILL_TO_PARENT_NO_PARENT`,
`PARENT_NOT_SYNCED`, `PARENT_LEVEL_INVALID` (parent is Standalone or Branch), `LOOP`. Blank level or `-None-` is unknown and never conflicts.
- [ ] Tests (`tests/test_payer.py`): standalone pays itself; branch with Bill to parent on pays via parent; off pays itself even with a parent; sub-parent chain (branch -> sub-parent -> parent,
  both on) ends at the parent; chain stops at the first account with it off; each issue code once; A->B->A is `LOOP` and terminates.
- [ ] Run (FAIL), implement (iterative walk with a visited set), run (PASS), commit.

### Task 3: Which contact (`payer_contact.py`)
**Interfaces:** `@dataclass(frozen=True) Picked(person: str, source: str, mobile: str, email: str, status: str)` with `source` in `Accounting|Primary` and `status` in `OK|NO_MOBILE|NO_CONTACT`;
`def pick_payer_contact(contacts: list[dict]) -> Picked | None` (None when no Accounting and no Primary contact; contact dicts as `crm_contacts` columns);
`def ph_mobile(raw) -> str` returns `639xxxxxxxxx` or `""` (accepts `+63 917...`, `0917...`, `917...`; rejects landlines and short numbers).
- [ ] Tests (`tests/test_payer_contact.py`): Accounting beats Primary; ties as specified; Primary used when no Accounting; none -> None; mobile normalisation cases; landline in Mobile -> NO_MOBILE;
  email only -> NO_MOBILE with the email; neither mobile nor email on the chosen contact -> NO_CONTACT.
- [ ] Run (FAIL), implement, run (PASS), commit.

### Task 4: Group invoices by payer x number (`engine_groups.py`)
**Interfaces:** `@dataclass InvoiceIn(number, balance: float, due_date, rule_due_date, customer_id, customer_name, account_id: str | None, salesperson, old_company_key, old_client_id)`;
`def build_groups(invoices: list[InvoiceIn], accounts: dict[str, Account], contacts_by_account: dict[str, list[dict]], today: str) -> GroupResult` where
`GroupResult.groups: list[Group]` (`key, payer_id, payer_name, person, mobile, email, invoices, branch_ids, branch_count, overdue_total, owner, collection_schedule, internal, jackson`)
and `GroupResult.fix: list[FixItem]` (`payer_id, payer_name, code, detail`; codes from Task 2 plus `NO_CONTACT`, `NO_MOBILE`). Invoices whose payer has an issue or no contact details are not grouped
(they appear only in `fix`, with their invoice numbers in `detail`). Internal accounts reuse `clients_build.is_internal`.
- [ ] Tests (`tests/test_engine_groups.py`): three branches billing to one parent with different own phones -> one group, parent's Accounting mobile, 3 branches; same number under two payers -> two groups;
  self-paying branch uses its own contact; email-only -> group key with the email and a `NO_MOBILE` fix item; no contact -> `NO_CONTACT`; hierarchy conflict -> `fix` only; 5 branches -> `branch_count` 5;
  overdue_total counts only invoices with `rule_due_date < today`.
- [ ] Run (FAIL), implement, run (PASS), commit.

### Task 5: Source loader and queue builder
**Interfaces:** `engine/source.py: load_inputs(session, settings, today) -> tuple[list[InvoiceIn], dict[str, Account], dict[str, list[dict]]]` (collectible invoices via `is_collectible`; customer -> account via
`InventoryCustomer.zcrm_account_id` or its linked contact's account; old keys from `api.contacts.build_clients`).
`engine/queue_builder.py: build_cycle(session, settings, now: datetime, *, shadow: bool, dry_run: bool) -> dict` returns `{"cycle_id", "groups", "rows_created", "rows_updated", "frozen", "by_status", "fix"}`.
Status order per group: `SKIPPED` (INTERNAL, NOT_SALES_TEAM, JACKSON_LIM, PDF_ONLY) -> `WAITING_APPROVAL` (no approved invoice) -> `SUPPRESSED` (open promise for its old company key with
`promise_date >= today`) -> `WAITING_SCHEDULE` (payer collection schedule not empty/`Any Day` and not today's weekday name) -> `PENDING`. TEXT row when any approved invoice has text true; CALL row only when
there is a mobile and any call true. Cycle row from `domain.cycle.cycle_start(now)`.
- [ ] Tests (`tests/test_queue_builder.py`, seeded invoices/accounts/contacts/approvals): approved group is PENDING with TEXT and CALL rows and a snapshot of only approved invoices; expired approval or unticked
  invoice stays out; no approval -> WAITING_APPROVAL; internal and non-Sales-Team and 5-branch groups SKIPPED with reason codes; promise -> SUPPRESSED; wrong weekday -> WAITING_SCHEDULE; re-running changes nothing
  and creates no duplicate; a row set to `SENT` is not rebuilt even if the approval changes; `dry_run` writes nothing; `shadow=True` marks rows shadow.
- [ ] Run (FAIL), implement, run (PASS), commit.

### Task 6: API and docs
**Interfaces:** `POST /v1/engine/cycles/build {dry_run: bool}` (allowed when `wave4.reminders` is `shadow` or `core`, or when `dry_run`; otherwise 409) -> the `build_cycle` summary;
`GET /v1/engine/queue?status=&kind=&q=` -> `{"count", "rows": [...]}` (latest cycle); `GET /v1/engine/contacts-to-fix` -> `{"count", "items": [...]}` (the `fix` list of a dry build).
- [ ] Tests (`tests/test_engine_queue_api.py`): 409 on n8n mode without dry_run, dry run allowed; shadow mode builds and the queue endpoint lists rows with filters; contacts-to-fix lists the codes; no key 401.
- [ ] Run (FAIL), implement, full suite + ruff, short note in `docs/cutover.md`, commit and push `core-backend`.
