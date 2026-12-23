# Database changes register

Every new table or column needs the owner's approval before its migration (or schema) is written. Each entry says
what it holds, why, who reads and writes it, and when it was approved. Tables that existed before this register
started (rgf-core migrations 0001-0034) are described in `app/models.py`.

## `zoho_gate` (shared database, used by rgf-core and rgf-purchases)

Approved: Prince, 18 Dec 2026 (Purchases design v4, point 1: shared PostgreSQL rate limiter, no Redis).
Contract and setup: `docs/zoho-gate.md`.

| Table | Holds | Written by | Read by | Size |
| --- | --- | --- | --- | --- |
| `zoho_budget` | Zoho calls counted per minute and per Manila day, for the organisation and for each service | both services, one row update per Zoho call | both services, `GET /v1/zoho/gate` | a few thousand rows; minute rows deleted after 2 days, day rows after 120 days |
| `zoho_limits` | the organisation's minute and day limits | the owner, by hand (SQL) | both services | 2 rows |

## `purchases_db` (rgf-purchases) – PROPOSED, waiting for approval

Purchases design v4, section 6. Phase 1 is a read-only copy of Zoho Books Purchases. Column names follow Zoho's
field names so Phase 2 (entry in the app) needs no redesign. Money is `numeric(18,2)`, rates `numeric(18,6)`, dates
`date`, times `timestamptz`. Only draft bills are ever sent to Zoho (Prince, 23 Dec 2026).

### Common columns (on every table marked *)

| Column | Type | Notes |
| --- | --- | --- |
| `id` | bigint identity | primary key |
| `source` | text, `zoho` or `app` | all `zoho` in Phase 1 |
| `zoho_org_id` | text | `826683343` |
| `zoho_id` | text, null for app rows | unique together with `zoho_org_id` |
| `zoho_last_modified` | timestamptz | Zoho's `last_modified_time`; an older copy never overwrites a newer one |
| `synced_at` | timestamptz | when we last saved it from Zoho |
| `deleted_in_zoho` | boolean, default false | tombstone, rows are never physically deleted |
| `raw` | jsonb | Zoho's full record (vendor bank numbers removed) |
| `created_at`, `updated_at` | timestamptz | |
| `created_by`, `updated_by` | text | `zoho-sync` in Phase 1; a person's login name later |

### Reference data

| Table | Columns (besides the common ones) | Indexes |
| --- | --- | --- |
| `pur_vendors`* | contact_name, company_name, vendor_display_name, tax_reg_no (TIN), email, phone, mobile, website, currency_code, payment_terms (int), payment_terms_label, outstanding_payable_amount, unused_credits_payable_amount, status | contact_name, status |
| `pur_vendor_contacts`* | vendor_id → pur_vendors, first_name, last_name, email, phone, mobile, designation, is_primary_contact | vendor_id |
| `pur_vendor_addresses`* | vendor_id → pur_vendors, address_type (billing / shipping / other), attention, address, street2, city, state, zip, country, phone | vendor_id |
| `pur_vendor_bank_accounts`* | vendor_id → pur_vendors, bank_name, account_holder_name, account_number_last4, ifsc_or_routing (masked), is_primary. **Full account numbers are never stored.** | vendor_id |
| `pur_items`* | name, sku, unit, description, purchase_rate, purchase_account_id, purchase_tax_id, item_type, status | name, sku |
| `pur_accounts`* | account_name, account_code, account_type, currency_code, status | account_type |
| `pur_taxes`* | tax_name, tax_percentage, tax_type (VAT / withholding / group), status | |
| `pur_payment_terms`* | payment_terms_label, payment_terms (days), is_default | |
| `pur_currencies`* | currency_code, currency_name, exchange_rate, is_base_currency | |

### Documents

| Table | Columns (besides the common ones) | Indexes |
| --- | --- | --- |
| `pur_purchase_orders`* | purchaseorder_number, vendor_id, date, delivery_date, reference_number, status, billed_status, received_status, currency_code, exchange_rate, sub_total, tax_total, total, delivery_address (jsonb), notes, terms | vendor_id, date, status, purchaseorder_number |
| `pur_purchase_receives`* | purchasereceive_number, purchaseorder_id → pur_purchase_orders, purchaseorder_number, vendor_id, date, status, billed_status, quantity_total, notes. Lines in `pur_line_items` (parent_type purchase_receive). Added 21 Dec 2026 (Prince: the menu matches Zoho, which has Purchase Receives) | date, purchaseorder_id |
| `pur_bills`* | bill_number, vendor_id, date, due_date, reference_number, status, currency_code, exchange_rate, sub_total, tax_total, adjustment, total, balance, notes, terms | vendor_id, date, due_date, status, bill_number |
| `pur_bill_purchase_orders` | bill_id → pur_bills, purchaseorder_id → pur_purchase_orders | unique (bill_id, purchaseorder_id) |
| `pur_expenses`* | date, account_id, paid_through_account_id, vendor_id (nullable), amount, sub_total, tax_id, tax_amount, total, is_billable, customer_name, reference_number, description, status | date, vendor_id, account_id |
| `pur_recurring_expenses`* | recurrence_name, repeat_every, recurrence_frequency, start_date, end_date, next_date, last_created_date, account_id, paid_through_account_id, vendor_id, amount, status | status, next_date |
| `pur_recurring_bills`* | recurrence_name, repeat_every, recurrence_frequency, start_date, end_date, next_date, last_created_date, vendor_id, total, status | status, next_date |
| `pur_vendor_payments`* | payment_number, vendor_id, date, amount, payment_mode, paid_through_account_id, reference_number, description, unused_amount, currency_code, exchange_rate | vendor_id, date |
| `pur_vendor_credits`* | vendor_credit_number, vendor_id, date, status, reference_number, currency_code, exchange_rate, sub_total, tax_total, total, balance, notes | vendor_id, date, status |
| `pur_line_items` | id, parent_type (purchase_order / bill / expense / vendor_credit / recurring_bill / recurring_expense), parent_id, zoho_line_item_id, item_order, item_id, account_id, name, description, quantity, unit, rate, discount, tax_id, tax_percentage, item_total, quantity_billed, quantity_received | (parent_type, parent_id) |
| `pur_payment_bills` | id, payment_id → pur_vendor_payments, bill_id → pur_bills, zoho_bill_payment_id, amount_applied, date | payment_id, bill_id |
| `pur_credit_bills` | id, vendor_credit_id → pur_vendor_credits, bill_id → pur_bills, zoho_credit_bill_id, amount_applied, date | vendor_credit_id, bill_id |
| `pur_attachments` | id, parent_type, parent_id, file_name, file_type, file_size, zoho_document_id, storage_key (null until downloaded), created_at | (parent_type, parent_id) |

Lines, payment allocations and credit allocations are replaced as a whole set in the same transaction as their
parent. The ids in `vendor_id`, `item_id`, `account_id` and `tax_id` point to our own rows (found by Zoho id).

### Sync and operations

| Table | Columns | Notes |
| --- | --- | --- |
| `pur_sync_state` | module (primary key), import_status (pending / running / done / failed), import_cursor (jsonb: page, last id), last_modified_seen, last_pull_at, last_weekly_check_at, sweep_cursor (jsonb: where a nightly / weekly run stopped: kind, page, window, ids seen), records_total, last_error, updated_at | one row per module, the import resumes from here; a stopped nightly / weekly run from sweep_cursor |
| `pur_events` | id, received_at, module, zoho_id, zoho_modified (text, as sent), status (received / processing / done / skipped / failed), attempts, next_attempt_at, processed_at, error, payload (jsonb, the small webhook body only) | unique (module, zoho_id, zoho_modified): duplicates are ignored; index (status, next_attempt_at) |
| `pur_sync_runs` | id, kind (import / webhook / nightly / weekly / manual), module, started_at, finished_at, status, calls_used, created, updated, unchanged, deleted, errors (jsonb) | one row per run, shown on the Sync status page |
| `pur_audit_log` | id, at, actor, action, subject_type, subject_id, detail (jsonb), request_id | same shape as rgf-core's `audit_log`. Bills saved from the Finance Hub: `bill.create.*`, `bill.edit.*` with the employee, login and changes |
| `pur_bill_writes` | id, request_id (unique), action (create / edit), state (sent / done / failed / unknown / not_draft), actor, zoho_id, vendor_zoho_id, bill_number, body_hash, body, expected_modified, result, error, attempts, created_at, updated_at | one row per Save of a draft bill, written before Zoho is called, so a retry never makes a second bill (migration 0004) |
| `pur_settings` | key, value (jsonb), updated_at, updated_by | `bill_writes`: the lock set when Zoho did not save a bill as a draft (migration 0004) |

Size estimate: a few tens of thousands of document rows and their lines; `pur_events` and `pur_sync_runs` older than
90 days are deleted by the weekly job.
