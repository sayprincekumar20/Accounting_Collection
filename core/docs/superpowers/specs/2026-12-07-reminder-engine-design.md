# Reminder engine in the backend (no n8n): design for approval

Status: **DRAFT for Prince's approval, 7 Dec 2026. No engine code is written until this is approved.**
Replaces n8n workflows 01, 02, 03/03a, 04-07, 13, 16, 17, 19, 20, 15/25/30, 31, 18 and the health monitor, plus the
never-finished 09 (delivery fallback), 11 (broken promise) and 12 (proactive follow-up). No new dependency on n8n.

## 1. Rules (Prince's, in force for everything below)

1. **Approval is mandatory.** Nobody is texted, emailed or called unless Accounting approved them on the Approve page in the
   current weekly cycle (Wednesday 00:00 Manila to the next Wednesday 00:00). Approval carries the invoices and the
   channels allowed per invoice.
2. **One reminder per client per week, then locked.** Once a reminder was delivered to a client, that client is locked for the
   rest of the cycle: no second automatic reminder.
3. **The reminder is about the same invoices that were approved**, nothing else, and the statement PDF that went with it is
   recorded ("Statement PDF (Dec 2, 9:21 AM)" on the Reminders page) so the AR team knows what the client received.
4. **Grouping = Parent account x Contact number**, invoices of all branches with the same contact combined (section 3).
5. **50 messages per channel per day**; the rest wait in a queue and go out on the next working day.
6. **No Zoho recheck before sending.** The approval is the check. The message uses the amounts frozen at approval.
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

## 3. Grouping: how n8n does it today and the change

**Today (n8n "Classify & Enrich Customers", "Apply Parent Contact Rule", "Group By Parent Company"; already ported in
`core/app/domain/contact_pick.py` and `clients_build.py`, parity-tested):**

1. A *branch* is one Zoho customer with collectible invoices (Inventory contacts with a receivable balance).
2. Its contact is chosen in this order: (a) branch account's **Accounting** contact, (b) **parent** account's Accounting
   contact, (c) branch account's **Primary** contact, (d) parent account's Primary contact, else none. Ties: both
   Accounting and Primary first, then most recently modified.
3. Phone = the contact's mobile, else phone, digits only; missing phone/email fall back to the Inventory customer.
   Normalised to `63xxxxxxxxxx`.
4. Branches of the same parent that share the same contact become ONE client:
   `client_id = PARENT NAME + "___" + email`, or `+ "___" + phone` if there is no email, or `PARENT___NOCONTACT`
   (shown, never contacted).
5. Approvals are stored per company (the part before `___`), so they survive a contact change. Accounts with 5+ branches are
   PDF only. Internal Rare accounts and owners outside the Sales Team are never contacted.

**The change you asked for:** the grouping key becomes **parent x contact number**.

- `group_key = PARENT NAME + "___" + normalised mobile number`. Same parent + same number = one client, one message, all
  invoices of those branches combined. Same number under two different parents = two clients (parent is part of the key).
- The **number is chosen first, by the same four-step contact order above**; email stays on the client as an attribute
  (used for the Email channel and the PDF), no longer part of the key.
- No usable mobile but an email: key is `PARENT___email`, reachable by Email only. Neither: `PARENT___NOCONTACT`.
- A landline or invalid number is not a mobile: it cannot take SMS/Viber/WhatsApp/voice (existing phone validation,
  Philippine mobile `639xxxxxxxxx`).
- Effect to know: two branches with different emails but the same number now merge (today they stay apart); one person
  with two numbers stays two clients.
- **Migration risk:** conversations, promises and escalations are keyed by the old `client_id`. The engine keeps an
  `old_client_id` alias on each group so history still lines up, and the dashboard shows the new key. Approvals do not
  change (per company).
- Because keys differ from n8n's, **shadow comparison matches at invoice level** (same set of invoices reminded on the same
  channel), not on client_id.

Decision D2 below asks you to confirm this reading before we build it.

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

Locks: unique `(cycle_id, group_key, kind)` in the database, so a second worker or a restart can never create or send a
second reminder. After the first delivered reminder the group's row is `LOCKED` for the cycle. A reply from the client
does not unlock; only a new cycle does (a human can still reply from Messages).

Limits: `channel_counters(day, channel)` counts every send; limit 50 per channel per day (config, seeded from n8n's value).
When the limit is reached, remaining rows go `WAITING_QUOTA`; the next working morning's release (Thu/Fri 09:00 like n8n 19)
takes them first, ahead of new rows. Counter increments in the same transaction that claims the row (no overshoot with two
workers).

Why no Zoho recheck: approval freezes `invoice_snapshot` (numbers, balances, due dates, allowed channels). If a client pays
after approval and before the send, they still get the reminder. Accepted by Prince. Mitigation, not a recheck: the reply
agent already handles "I paid" and escalates; the weekly Zoho refresh marks the row `PAID` for the next cycle.

## 7. Messages and documents

Templates are copied verbatim from n8n (SMS up to 155 chars with fallbacks, Viber/WhatsApp text, Email long form with
branch and invoice lines, Grace's call script variables), read per slice. The text is built only from `invoice_snapshot`.
Statement PDF: the version approved is attached/sent as a **file, never a link**; `reminder_queue.statement_id` points to the
`statements` row, and the Reminders page shows "Statement PDF (date time)" next to the last reminder (the line in your
screenshot), so AR can see exactly what the client received last week.

## 8. Voice (Grace)

Pump every 3 minutes, 2 clients per run, office hours (Wed-Fri 09:00-16:57 Manila, Friday ends 17:00), voice limit from
`channel_counters`. Call placed through Vapi with the same assistant and variables; end-of-call webhook (already built)
records the result. One retry: no answer/busy/voicemail -> one more call about 2 hours later, or 09:30 next working day if it
falls after hours; none after the Friday 17:00 close-out. Texts go out before calls (customers get the message first).
A promise recorded during the call suppresses further contact.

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
rows stuck, error rate over threshold, provider auth failing, bounce spike; alerts to the dashboard (and Cliq if you allow).

## 10. Scheduling (Asia/Manila, all editable in `engine_schedule`, seeded from n8n times read per slice)

| Job | When (as n8n today, to confirm per slice) |
| --- | --- |
| Queue build | after Wednesday approvals / on demand; re-run safe |
| Text release | batches every 2 h in office hours Wed-Fri; Thu/Fri 09:00 continuation of WAITING_QUOTA |
| Voice pump | every 3 min, Wed-Fri 09:00-16:57 |
| Close-out + report of unreached clients | Friday 17:00 |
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
Exit to `core` needs: 2 full weekly cycles with zero unexplained differences, then your explicit go.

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
5+ branches. Limits: 49/50/51 sends, overflow carried to next day first, counter race. Kill switch: on before build, between
claim and send, mid-batch, voice pump stopped; unreadable switch = nothing sent. Retry: transient then success, three
failures then fallback, unknown outcome never resent, permanent failure, delivery-failed callback. Voice: no answer, retry
2 h later, after-hours retry to 09:30, Friday after 17:00, promise made on the call. Time: Manila boundaries (Wed 00:00,
Fri 17:00), DST not applicable, restart catch-up outside office hours. Logs: every outcome has an event with a reason code.
Shadow: DryRunSender cannot reach a provider (HTTP stub raises), comparison finds a seeded difference. Safety: lock-test extended
to the engine; environment guard unchanged. Parity on real data stays outside the repository.

## 17. Decisions I need from you

- **D1. What does "locked for the week" cover?** My proposal: one reminder *message* (first delivered channel) and one call
  sequence (call + the single retry) per client per cycle, text before call as today. Or lock everything after the first
  contact of any kind?
- **D2. Grouping:** confirm key = parent + mobile number (email only when no mobile), contact chosen by the existing 4-step
  order, and that merging branches with different emails but the same number is what you want.
- **D3. Shadow exit:** is two clean weekly cycles enough before you consider switching?
- **D4. Daily limit:** 50 per channel each for SMS, Viber, WhatsApp, Email and Voice, or different numbers per channel?
- **D5. Alerts:** health and close-out alerts to the dashboard only, or also to Cliq (as n8n does today)?

## 18. Not yet read (read-only, per slice, before building it)

Exact template texts and schedule times in workflows 01, 04-07, 13, 16, 17, 19, 20, 31, 18, 15/25/30; v3's queue row fields and
`preferred_channel`; `channel_counters` limits. Anything that differs from this design is brought back to you, not guessed.
