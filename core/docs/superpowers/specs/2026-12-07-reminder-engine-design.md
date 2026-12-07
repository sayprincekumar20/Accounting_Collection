# Reminder engine in the backend (no n8n): design for approval

Status: **DRAFT for Prince's approval, 7 Dec 2026. No engine code is written until this is approved.**
Replaces n8n workflows 01, 02, 03/03a, 04-07, 13, 16, 17, 19, 20, 15/25/30, 31, 18 and the health monitor, plus the
never-finished 09 (delivery fallback), 11 (broken promise) and 12 (proactive follow-up). No new dependency on n8n.

## 1. Rules (Prince's, 7 Dec, in force for everything below)

1. **Approval locks the invoices.** A client is contacted only for the invoices Accounting approved for this weekly cycle
   (Wednesday 00:00 to the next Wednesday 00:00 Manila). Those invoices are frozen at approval (`invoice_snapshot`): the
   reminders, the call and the PDF use exactly them, and no other invoice is added during that week. New invoices wait for
   the next cycle's approval. No approval this cycle = no contact at all.
2. **Two reminders per client per week: one text, one call.** Grace calls only between **12:00 and 18:00**. If the call is
   not answered, she calls again once about 2 hours later the same day, and that second call may run until **19:00** so the
   client is completed the same day. If 2 hours later would be after 19:00, it moves to the next working day, 12:00-18:00.
   If the client is still not reached (or Friday has no next day), the engine stops,
   marks the client **"Call not reached"** and shows it to the AR team on the dashboard (and in the Friday close-out). Only AR
   decides next: the existing **Call again** button, or a manual call. No automatic third call.
3. **Statement PDF.** The Reminders page shows (a) the PDF that was sent last time and (b) a preview for the newly selected
   invoices of this week. Downloaded file name: `(BRANCH) PARENT - Statement - YYYY-MM-DD`, for example
   `(MANILA WET MARKET) FOUR C'S MEAT TRADING - Statement - 2026-11-25`. Sent to clients as a file, never a link.
4. **Grouping by who pays** ("Bill to parent", "Account Level", contact rules): section 3.
5. **100 messages per channel per day** (SMS, Viber, WhatsApp, Email and Voice); the rest wait in a queue and go out on the
   next working day.
6. **No Zoho recheck before sending.** The approval is the check.
7. **Everything is logged**: sent, failed, skipped, retried, delivery status, and the reason each time.
8. **Global kill switch** for every production message and every Grace call.
9. **Shadow mode first**: n8n keeps sending; the backend runs the same cycle beside it and sends nothing.
10. Standing: the backend never writes to Zoho; outbound stays locked until Prince says so; nothing goes live without his
    explicit permission; test only on ZOHO FORM TEST ACCOUNT; provider webhooks untouched until cutover.

## 2. Goals, non-goals, anti-goals

Goals: same reminders n8n sends today, faster and fully traceable; humans only handle approvals, escalations and manual replies.
Non-goals: new channels, changing the wording customers see (templates are ported verbatim), editing Zoho, changing the
approval screen's behaviour.
Anti-goals (a failure even if it "works"): a customer messaged twice in a week; anyone contacted without approval this
cycle; a message sent while the kill switch is on; a send whose outcome is unknown being sent again automatically.

## 3. Grouping: who pays, and which contact

**Today in n8n** (ported in `core/app/domain/contact_pick.py`, `clients_build.py`): contact order is branch Accounting, parent
Accounting, branch Primary, parent Primary; branches of one parent sharing a contact become one client keyed
`PARENT___email` (else phone, else NOCONTACT); approvals are stored per company.

**New rule (Prince, 7 Dec):**

1. **Who pays (the payer account).** For each account with open invoices, read **Bill to parent** on its Zoho account.
   - **Enabled**: its overdue invoices are received and paid by its **parent**. They move to the parent's reminder. The
     branch's own contact numbers are **ignored**; only the parent's contact is used.
   - **Disabled**: the account pays for itself, even if it has a parent. Its own contact is used (step 3).
   - If the parent also has Bill to parent enabled (Sub-Parent), keep going up until an account with it disabled or with no
     parent: that account is the payer. A loop (A -> B -> A) is a data error, not followed.
2. **Confirm the hierarchy with Account Level** (Standalone, Branch, Parent, Sub-Parent) in addition to the existing
   Parent Account link n8n already uses. If they disagree (Branch or Sub-Parent with no parent, Standalone that has a
   parent, Bill to parent enabled but no parent), the client is **not contacted** and goes to **Contacts to Fix** with
   the reason.
3. **Which contact (for the payer account only):**
   1. a contact with **Contact of = Accounting**: use its **Mobile number and Email**;
   2. else a contact marked **Account Primary Contact**: use its Mobile and Email;
   3. else **Contacts to Fix** (existing dashboard module). Not contacted. (No fallback to Inventory phone/email any more.)
   4. A contact with an **email but no mobile** gets an **email-only reminder** (no text, no call) **and** is also listed in
      Contacts to Fix as "no mobile number", so AR can complete it. Neither mobile nor email: Contacts to Fix only.
4. **Group key = payer account x contact mobile number.** All invoices of every branch that bills up to that payer, and
   the payer's own, combine into one client, one text, one call, one PDF. Email is an attribute of the contact (Email channel
   and statement), not part of the key.
5. Unchanged: approvals per company, 5+ branches PDF only, internal accounts and owners outside the Sales Team never
   contacted, Landline numbers cannot take SMS/Viber/WhatsApp/voice (Philippine mobile `639xxxxxxxxx` only).

**Where "Bill to parent" is:** a checkbox on the Zoho CRM Account page (Overview, next to Customer Status; ticked = enabled),
confirmed from Prince's screenshot of FAMOUS GROUP OF COMPANIES INC. Its API name is **not yet known**: it is not in the field
list the read-only Zoho connection returns (184 Accounts fields) and guessed names are rejected. Needed from Prince: its API
name (Zoho CRM > Setup > Developer Hub > APIs > API Names > Accounts), or the backend's own Zoho keys will be tried first in
slice 2. The sync will add it to `crm_accounts.bill_to_parent` (additive column, read-only copy; Zoho is never written).

Effect on shadow comparison: this deliberately differs from n8n (branch contacts ignored, no Inventory fallback, key by
number). The comparison therefore reports two lists: *unexpected differences* and *differences caused by the new rule*
(each with the rule that explains it), and matches at invoice level, not client_id. History keeps an `old_client_id` alias.

## 4. Approaches considered

| Approach | Trade-off | Verdict |
| --- | --- | --- |
| A. Port n8n step by step into backend jobs, run in shadow, switch by a switch | Safest, parity provable, matches how waves 1-3 went | **Chosen** |
| B. Redesign the whole flow first, compare later | Cleaner code but nothing to prove it equals n8n; risk of a missed rule | Rejected |
| C. Keep n8n as the sender and only move the queue to the backend | Leaves n8n in the path, against "remove n8n completely" | Rejected |

Scheduler: in-process loop inside the backend, one leader at a time via a Postgres advisory lock (chosen) versus Celery/Redis
(extra moving parts, a new service on Dokploy for one weekly job set) or Dokploy cron hitting an endpoint (works, but then
the schedule lives outside the code and tests). Calls per day are small; Postgres is enough.

## 5. Architecture

```
Approve page (AR)  -->  approvals (existing)              Zoho -> invoices (existing copy, backend reads only)
        |                                                          |
        +--------------> QUEUE BUILDER ----------------------------+
                          groups by parent x number, applies rules, writes reminder_queue (one row per group per kind)
                               |
              SCHEDULER (Manila, leader lock) -- release jobs -- check kill switch + limits
                               |
                          COMPOSER  (templates ported verbatim; text from the frozen approval snapshot; statement PDF version)
                               |
                          SENDER  -> outbound.ensure_allowed() -> [kill switch] -> provider (Gmail / Telerivet / Twilio / Vapi)
                               |                                    shadow mode: DryRunSender writes "would send", nothing leaves
                          ATTEMPTS + EVENTS (logs)  <-- delivery callbacks (SMS status, Vapi end-of-call, Gmail bounces)
                               |
                          RETRY / FALLBACK / CLOSE-OUT / REPORTS / HEALTH
```

Modules (all new, under `core/app/engine/`): `queue_builder`, `grouping`, `compose`, `limits`, `release`, `send` (per
channel, reuses `app/senders`), `retry`, `voice`, `closeout`, `reports`, `bounce`, `health`, `scheduler`, `shadow`.

## 6. Cycle and queue logic (ported from n8n 02/01, to be proved by parity)

Queue row statuses: `STALE`, `SKIPPED` (with reason), `SUPPRESSED` (promise active), `WAITING_APPROVAL`, `WAITING_SCHEDULE`
(collection day not today), `PENDING`, `WAITING_QUOTA`, `PROCESSING`, `SENT`, `DELIVERED`, `FAILED`, `PAID`, `LOCKED`.

Build (per cycle, re-run safe): for each group with an open balance: not Sales Team, internal, 5+ branches (PDF only), no
contact, JACKSON LIM sales person -> SKIPPED with reason. Approval not valid this cycle -> WAITING_APPROVAL. Promise active
-> SUPPRESSED until its date. Collection schedule day not today -> WAITING_SCHEDULE. Otherwise PENDING, ordered by collection
schedule priority then amount. Channel: preferred by contact (SMS or Viber for mobiles, Viber when the number is a Viber
account and overdue > 0, else SMS; Email when there is only an email), restricted to what Accounting allowed per invoice.

Locks: unique `(cycle_id, group_key, kind)` in the database (`kind` = TEXT or CALL), so a second worker or a restart can
never create or send a second text or a second call sequence. After the delivered text the TEXT row is `LOCKED`; after the call
is answered (or the retry is used) the CALL row is `LOCKED`; still not reached -> `CALL_NOT_REACHED` for AR. The invoice
snapshot is frozen at approval and cannot change once anything was sent. A reply from the client does not unlock; only a new
cycle does (a human can still reply from Messages).

Limits: `channel_counters(day, channel)` counts every send; limit 100 per channel per day, including voice (config).
When the limit is reached, remaining rows go `WAITING_QUOTA`; the next working morning's release (Thu/Fri 09:00 like n8n 19)
takes them first, ahead of new rows. Counter increments in the same transaction that claims the row (no overshoot with two
workers).

Why no Zoho recheck: approval freezes `invoice_snapshot` (numbers, balances, due dates, allowed channels). If a client pays
after approval and before the send, they still get the reminder. Accepted by Prince. Mitigation, not a recheck: the reply
agent already handles "I paid" and escalates; the weekly Zoho refresh marks the row `PAID` for the next cycle.

## 7. Messages and documents

Templates are copied verbatim from n8n (SMS up to 155 chars with fallbacks, Viber/WhatsApp text, Email long form with
branch and invoice lines, Grace's call script variables), read per slice. The text is built only from `invoice_snapshot`.
Statement PDF: sent as a **file, never a link**. `reminder_queue.statement_id` points to the `statements` row that was sent; the
Reminders page shows "Statement PDF (date time)" for the last one sent plus a preview for the newly selected invoices.
Download name `(BRANCH) PARENT - Statement - YYYY-MM-DD` (date = the statement's date; for a client consolidated under a payer the
PARENT ACCOUNT name is used in place of an individual branch name); characters not allowed in file names
(`/ \ : * ? " < > |`) are replaced, apostrophes kept.

## 8. Voice (Grace)

Pump every 3 minutes, 2 clients per run, **first calls 12:00-18:00 Manila, Wed-Fri** (texts go out in the morning, calls after
noon). Capacity is not the limit: 2 per 3 minutes is up to 240 calls in the 6 hours, while the daily voice limit is 100. Call placed through Vapi with the same assistant and variables; end-of-call webhook (already built)
records the result. The text goes out first; the call is the client's second reminder of the week.
Not reached (no answer, busy, voicemail, failed to start): one more call 2 hours later the same day, allowed until 19:00; a
first call that would put it after 19:00 gets its second call the next working day, 12:00-18:00. Still not reached (or it is
Friday and 19:00 has passed): row becomes `CALL_NOT_REACHED`, listed for AR on the dashboard with **Call again**
(places exactly one call, audited, kill switch respected) or "I will call manually" (marks it handled with who and when).
Nothing is called automatically after that. A promise recorded on the call suppresses further contact.

## 9. Retry, fallback and error handling

| Outcome | Action |
| --- | --- |
| Timeout, 5xx, 429, network error **before** the provider accepted | retry after 1 min, 5 min, 15 min (max 3), only inside office hours |
| Timeout **after** the provider may have accepted (unknown) | mark `UNKNOWN`, **never resend automatically**; check provider status, else alert AR |
| Permanent: invalid number, 4xx, bounce | `FAILED` with reason, then fallback chain Email -> Viber -> SMS -> WhatsApp, only channels Accounting allowed, still bound by lock and limits |
| Kill switch on | nothing leaves; rows stay `PENDING`, event `BLOCKED_KILL_SWITCH` |
| Provider rate limit | back off, do not count against the daily limit |
| Delivery receipt "failed" later | event + fallback, same rules |
| Worker crash while `PROCESSING` | row reclaimed after 10 min only if no provider id was stored; else `UNKNOWN` |

Every failure writes an event with a reason code; nothing is swallowed. Health job flags: no run in expected window, queue
rows stuck, error rate over threshold, provider auth failing, bounce spike; alerts on the dashboard only (no Cliq).

## 10. Scheduling (Asia/Manila, all editable in `engine_schedule`, seeded from n8n times read per slice)

| Job | When (as n8n today, to confirm per slice) |
| --- | --- |
| Queue build | after Wednesday approvals / on demand; re-run safe |
| Text release | batches every 2 h in office hours Wed-Fri; Thu/Fri 09:00 continuation of WAITING_QUOTA |
| Voice pump | every 3 min, Wed-Fri 12:00-18:00 (second calls until 19:00) |
| Close-out + report of unreached clients | Friday **19:15** (was 17:00 in n8n; moved because calls now run until 19:00) |
| Bounce watcher | every 15 min |
| Health monitor | every 5 min |
| Weekly AR report | per workflows 15/25/30 |
| Broken-promise recheck, proactive follow-up | daily (new, were never live) |

One leader at a time (advisory lock); a missed run catches up on restart but never sends outside office hours.

## 11. Global kill switch

Two layers, both checked immediately before each provider call and again at claim time (fail-closed: if the check cannot be
read, nothing is sent):
1. `OUTBOUND_ENABLED` (environment). Off today everywhere. Production starts off.
2. `engine_controls.kill_all` (database, flipped from the dashboard in one click, audited with who and why), plus
   `kill_voice` and per-channel pauses. Turning it on stops releases and calls in progress queue; a call already ringing
   cannot be recalled (Vapi), so the pump stops placing new ones.
The dashboard shows a red banner whenever any layer blocks sending.

## 12. Database (migrations 0020+, all new tables, nothing existing changed except additive columns)

- `engine_controls(key pk, value jsonb, updated_by, updated_at)`: kill_all, kill_voice, pause per channel, limits.
- `engine_cycles(id, start_at, end_at, status, built_at, closed_at)`.
- `reminder_queue(id, cycle_id, group_key, old_client_id, parent_key, contact_number, contact_email, kind [TEXT|CALL],
  channel, status, reason_code, reason, approval_id, invoice_snapshot jsonb, statement_id, overdue_total, priority,
  scheduled_for, attempts, claimed_at, sent_at, locked_at, shadow bool; UNIQUE(cycle_id, group_key, kind))`.
- `reminder_attempts(id, queue_id, channel, provider, started_at, finished_at, outcome [SENT|FAILED|UNKNOWN|BLOCKED|DRY_RUN],
  provider_message_id, http_status, error_code, error_text, retry_at, message_text, message_hash, dry_run)`.
- `delivery_events(id, attempt_id, status, at, raw jsonb)`: callbacks, receipts, bounces.
- `reminder_events(id, queue_id, event, reason_code, detail jsonb, actor, at)`: append-only timeline (QUEUED, SKIPPED, LOCKED,
  RETRY_SCHEDULED, SENT, DELIVERED, FAILED, FALLBACK, BLOCKED, MANUAL_*). This is the log the dashboard shows.
- `channel_counters(day, channel, sent, daily_limit, PK(day, channel))`.
- `engine_runs(id, job, started_at, finished_at, ok, counters jsonb, error)`: scheduler and health.
- `engine_schedule(job pk, cron, tz, enabled)`.
- `shadow_comparisons(id, cycle_id, kind, n8n_count, core_count, only_n8n jsonb, only_core jsonb, different jsonb, created_at)`.
Customer contact data lives in existing tables; snapshots hold only what the message needs. No customer data in the repo.

## 13. API (service key + acting user, like the existing endpoints; every write audited)

`GET /v1/engine/status` (kill layers, mode, next runs, counters) - `POST /v1/engine/kill-switch {on, reason}` -
`GET /v1/engine/queue?cycle&status&channel&q` - `GET /v1/engine/queue/{id}/events` - `POST /v1/engine/queue/{id}/skip|retry`
(manual, audited, retry only if not locked and kill switch off) - `POST /v1/engine/cycles/build {dry_run}` -
`POST /v1/engine/run/{job} {dry_run}` - `GET /v1/engine/cycles/{id}/summary` (sent, failed, skipped, waiting by reason) -
`GET /v1/engine/shadow/report` - `GET /v1/engine/reports/close-out` - delivery callbacks `POST /v1/webhooks/sms-status`,
`/whatsapp-status`, existing Vapi end-of-call, Gmail bounce intake. Dashboard: Reminders shows last-reminder status and
statement version per client; a new Engine page (kill switch, queue, logs, shadow differences). Backend never writes to Zoho.

## 14. Shadow mode (parallel with n8n, nothing sent)

New switch `wave4.reminders`: `n8n` (today) -> `shadow` -> `core`. In shadow, the engine runs the whole pipeline (build, limits,
compose, schedule, retries) but its sender is `DryRunSender`: it writes `reminder_attempts` with `dry_run=true`, the exact text and
channel it *would* send, and calls no provider (the lock-test also pins that no HTTP leaves). n8n is untouched and keeps
sending. Compare daily and per cycle against n8n's `reminder_queue` and `message_logs` (read-only imports):
same invoices reminded, same channel, same day, same text (after template normalisation), same counts and overflow, same
skips with the same reasons. Differences go to `shadow_comparisons` and the Engine page, each explained or fixed.
Exit to `core` needs at least **2 clean weekly cycles** and then your explicit go. "Clean" means all of: data accuracy (amounts and
invoices match the approval), correct customer grouping (payer and contact as per section 3), **zero duplicate reminders**,
AR approval enforced (nobody queued without a valid approval), correct channel routing, and errors handled as in section 9.
Payment status is not validated by the engine at all: AR checks the invoices before approving them and the invoice data is
fetched live at that time (rule 6), so there is no extra check or report for it.

## 15. Slices (each locked, tested, shown to you before the next)

1. Foundations: tables, kill switch, schedule, scheduler with leader lock, DryRunSender, engine status API.
2. Grouping (parent x number) and queue builder, parity against n8n queue rows (invoice level).
3. Composer: templates, statement version link, limits and overflow.
4. Text channels (Email, SMS, Viber, WhatsApp) sending path, retry and fallback, delivery callbacks (dry-run only).
5. Grace voice pump, retry call, end-of-call handling.
6. Friday close-out, weekly reports, bounce watcher, health monitor, promise recheck, proactive follow-up.
7. Dashboard: Reminders columns, Engine page, kill switch button.
8. Shadow comparison tool and two-cycle run, then the cutover checklist (production service, webhooks, rotate secrets,
   unlock outbound last, retire n8n).

## 16. Testing scenarios (all automated, no real sends; real providers never called)

Approval: not approved / approved last week (expired) / approved this cycle / invoice unticked / channel unticked / re-approved
mid-week. Lock: second build, two workers racing, restart mid-send, client replies after reminder. Grouping: same parent+same
number across 3 branches, same number different parents, two emails one number, no number with email, no contact, landline,
5+ branches. Limits: 99/100/101 sends, overflow carried to next day first, counter race. Kill switch: on before build, between
claim and send, mid-batch, voice pump stopped; unreadable switch = nothing sent. Retry: transient then success, three
failures then fallback, unknown outcome never resent, permanent failure, delivery-failed callback. Voice: no answer, retry
2 h later, first calls only 12:00-18:00, second call at +2 h allowed until 19:00, later moves to next working day 12:00-18:00, Friday after 19:00 = Call not reached, promise made on the call. Time: Manila boundaries (Wed 00:00,
Fri 19:15 close-out), DST not applicable, restart catch-up outside office hours. Logs: every outcome has an event with a reason code.
Shadow: DryRunSender cannot reach a provider (HTTP stub raises), comparison finds a seeded difference. Safety: lock-test extended
to the engine; environment guard unchanged. Parity on real data stays outside the repository.

## 17. Decisions

Settled by Prince on 7 Dec: lock scope (rule 2), grouping by who pays (the field is on the Account page), email-only reminder
plus Contacts to Fix when there is no mobile, parent account name in the PDF name, voice calls 12:00-18:00 with the second call
allowed until 19:00 the same day, two clean shadow cycles (criteria in section 14), 100 per channel including voice, alerts on
the dashboard only (nothing to Cliq), no payment-status validation (AR already did it).

Still open:
- **D6b. API name of "Bill to parent"** (see section 3). Blocks slice 2 only.
- **My calls to check (D13):** Friday close-out moves from 17:00 to 19:15 so it runs after the last calls; a client whose second
  call cannot be made the same day by 19:00 gets it next working day 12:00-18:00 (Friday: Call not reached for AR).

## 18. Not yet read (read-only, per slice, before building it)

Exact template texts and schedule times in workflows 01, 04-07, 13, 16, 17, 19, 20, 31, 18, 15/25/30; v3's queue row fields and
`preferred_channel`; `channel_counters` limits. Anything that differs from this design is brought back to you, not guessed.
