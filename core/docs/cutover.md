# Cutover runbook: from n8n to the RGF backend

Status: DRAFT for Prince's approval. Nothing here has been done. Nothing goes live without his permission, and sending
stays locked (OUTBOUND_ENABLED false) until he explicitly allows it.

## What stays true throughout
- One public link only: https://accounting.rareglobalfood.com (the production dashboard service).
- rgf-core and dv-engine stay private. dashboard-staging is for testing only and is retired at the end.
- The backend never writes to Zoho. Replies are drafts that a named person approves.
- Roll back any wave to n8n with one call (`/v1/switches`); n8n workflows are archived only after proof.

## Stage 0: staging is clean (done or in progress)
- check_env on rgf-core-staging shows ok for every line except PUBLIC_BASE_URL and VOICE_WEBHOOK_SECRET.
- gmail_intake and try_reply behave (promise recorded, no approval wording, handoff suppresses the reply).
- Reply drafts page reviewed by the AR team for a week of real Gmail drafts (`AUTO_INTAKE_MINUTES=10` on staging).

## Stage 1: production backend
1. Create a NEW Dokploy compose service `rgf-core` (branch merged from core-backend), with a CLEAN database.
   Do not copy the staging database.
2. Set the same variables as staging (see check_env). New values: a fresh SERVICE_API_KEY, fresh CORE_POSTGRES_PASSWORD.
3. Run the history import once with `--dry-run`, review the counts, then for real (the only step that reads n8n).
4. Set CORE_URL and CORE_API_KEY on the production dashboard service. Redeploy it. Nothing switches yet.

## Stage 2: public path for provider webhooks
rgf-core is private, so the production dashboard domain must forward `/v1/webhooks/*` to rgf-core (this forwarding is
NOT built yet; it is a small dashboard route or a Dokploy/Traefik path rule, decided when we start this stage).
Then set PUBLIC_BASE_URL=https://accounting.rareglobalfood.com (no trailing slash).

## Stage 3: move the waves one at a time (each is reversible)
Order: read-only first, then drafts, sending last.
1. Zoho sync and approvals (reads only).
2. Context, escalations, reply drafts (internal only).
3. Inbound channels, one provider at a time, each confirmed by a real test message from a test number:
   - Email: turn on AUTO_INTAKE_MINUTES.
   - WhatsApp: in Twilio, set the incoming-message URL to `<PUBLIC_BASE_URL>/v1/webhooks/whatsapp`.
   - SMS and Viber: in Telerivet, edit the service URLs ("n8n AR Reply Agent (custom)" in Accounting Automation and
     "Webhook Service" in Main Sales) to `<PUBLIC_BASE_URL>/v1/webhooks/sms`. Their secrets must be in SMS_WEBHOOK_SECRETS.
     The Main Sales service is shared with the Sales team: tell them before editing it.
   - Voice: in Vapi, point the tool URLs at `<PUBLIC_BASE_URL>/v1/webhooks/voice/tool/...` and the server URL at
     `/v1/webhooks/voice/end-of-call`, with the x-vapi-secret header equal to VOICE_WEBHOOK_SECRET.
4. Outbound (reminders, replies): only when Prince says so. Needs its own plan, test numbers first, per channel.

## Stage 4: retire n8n
- Archive the accounting workflows one at a time after a full week with no traffic on them (including 36 and 37).
- Delete N8N_* variables from services; remove the history import tool and the old mirror/switch code.
- Retire dashboard-staging and any n8n links.

## Housekeeping before cutover
- Rotate: ZOHO_EVENTS_SECRET, Twilio Auth Token, Telerivet service secrets, Vapi secret, any key ever pasted in chat.
- Revoke the GitHub token that appears in the git remote URL.
- Remove workflow 21's 5+ branch override; delete zz_TEMP workflows and test rows.
- The queue rows still awaiting approval and the approvals to keep are listed in the owner's notes (no customer names
  in this repository).

## Known limits at cutover
- Viber and SMS attachments are not read yet (WhatsApp images and PDFs are).
- Voice-note audio is not transcribed.
- Viber replies are drafted only for contacts in the group "AR Collections - Viber".
- Overview figures and reports on the new dashboard are not finished.

## Staging and production are separate (enforced)

- Staging: `docker-compose.dokploy.yml` (aliases `rgf-core-api`, `rgf-core-postgres`; `OUTBOUND_ENABLED` is a fixed `"false"`).
- Production: `docker-compose.production.yml`, a separate Dokploy service with its own aliases (`rgf-core-prod-api`,
  `rgf-core-prod-postgres`), volumes, database and passwords. `OUTBOUND_ENABLED` defaults to false; sending starts only
  when you set it to true in that service on purpose. The dashboard's `CORE_URL` must point at `rgf-core-prod-api` for
  `accounting.rareglobalfood.com` and at `rgf-core-api` for `dashboard-staging`.
- The app refuses to start when: staging has outbound on, production has no `SERVICE_API_KEY`, or production points at
  the staging database host. Tests pin all of this (`tests/test_environment_separation.py`).

## Reminder engine foundations (slice 1, nothing sends)

Design: `docs/superpowers/specs/2026-12-07-reminder-engine-design.md`. Slice 1 adds the tables (migration 0020), the kill switch
(`GET /v1/engine/status`, `POST /v1/engine/kill-switch`: everything, voice, or one channel; a reason is required and audited), the send
guard every sender will call (`app/engine/guard.py`, fails closed), `DryRunSender` (writes what would be sent, reaches nothing) and the
Manila-time scheduler (one process at a time). The scheduler is OFF unless `ENGINE_SCHEDULER_ENABLED=true`; its only job today is a
heartbeat. Switch `wave4.reminders` stays `n8n`. Outbound is still locked.

## Reminder engine: queue builder (slice 2)

- `POST /v1/engine/cycles/build {"dry_run": true}` shows what this week's queue would be and writes nothing. A real build (`dry_run: false`) is refused (409) until `wave4.reminders` is `shadow` or `core`.
- `GET /v1/engine/queue` (filters `status`, `kind`, `q`) and `GET /v1/engine/contacts-to-fix` are read-only. Nothing in this slice sends a message or a call.
- Needs migration 0021 (`Bill_to_parent`). Before the first shadow cycle on staging run `python -m app.tools.check_zoho_fields` to confirm the backend's Zoho keys can read `Bill_to_parent`.

## Reminder engine: composer and daily limit (slice 3)

- Channel rule (copied from n8n workflow 01): a mobile with 11+ digits and something overdue goes by Viber, any other mobile by SMS, an email alone by email. Texts are built only from the frozen invoice snapshot; the statement goes as a file, never a link.
- Daily limit: `ENGINE_DAILY_LIMIT` (default 100) per channel per Manila day, voice included, counted in `engine_counters` (migration 0022). Shadow sends are counted apart from real ones. Rows over the limit wait as `WAITING_QUOTA` and are released first the next morning.
- `GET /v1/engine/queue/{id}/preview` shows the exact text and statement file name of a row. It sends nothing.

## Reminder engine: sending path (slice 4, dry-run only)

- A text row is sent only from PROCESSING (claimed through the daily limit). A row with an attempt that went out, may have gone out (UNKNOWN) or was a dry run is never sent again.
- Retry: 1, 5, 15 minutes for temporary failures (network before the provider accepted, 5xx, 429); then the fallback. A timeout after the provider may have accepted is UNKNOWN and is never resent automatically.
- Fallback chain (from n8n workflow 09, which is switched OFF in n8n today): email -> Viber -> SMS -> WhatsApp; SMS -> Viber -> WhatsApp; Viber -> WhatsApp. Each channel gets its own text. Nothing left -> FAILED / NO_FALLBACK, shown to AR.
- Delivery receipts: `POST /v1/engine/receipts` (delivered | failed). A late "failed" never undoes "delivered". **Provider status webhooks are NOT pointed at the backend yet**; translating Telerivet/Promotexter/Twilio receipts is a cutover task, done only with Prince's OK.
- `GET /v1/engine/queue/{id}/log` shows every event and attempt of a row.
- Shadow rows always use the dry-run transport. The real sender only does SMS text today; Viber, WhatsApp and email need file sending built (cutover) and are blocked (`NO_FILE_SUPPORT`) until then.
- Scheduler jobs `text_release` (Wed-Fri 09:00-17:00 every 2 h) and `quota_release` (Thu/Fri 09:00) are seeded OFF. The times are placeholders to confirm with Prince before they are switched on. In n8n mode they do nothing even if on.

## Reminder engine: Grace's calls (slice 5, dry-run only)

- Windows (Prince, 7 Dec): first calls 12:00-18:00 Wed-Fri Manila. A missed call is retried 2 hours after the end-of-call report, same day, up to 19:00; otherwise at 12:00 the next working day (Wed->Thu, Thu->Fri); on Friday there is no next day. A second miss, or no time left, sets the row to `CALL_NOT_REACHED` (AR sees it: `GET /v1/engine/call-not-reached`). There is never an automatic third call.
- "Not reached" outcomes (busy, no answer, voicemail, provider errors, silence with nobody speaking) are copied from n8n's Voice Call End Webhook.
- The text goes first: a client is called only once its TEXT row is no longer waiting (PENDING / PROCESSING / WAITING_*), like n8n's pump. An open payment promise stops the call. Up to 2 calls per 3-minute run; the daily voice limit (100) applies.
- AR's **Call again**: `POST /v1/engine/queue/{id}/call-again` (named person required) places one call now for a CALL_NOT_REACHED client, outside the window too, still stopped by the outbound lock, the kill switch and the limit.
- `POST /v1/engine/call-reports` and the existing `/v1/webhooks/voice/end-of-call` both feed the same function (the webhook only acts in shadow/core mode). **The Vapi webhook is NOT pointed at the backend yet** (cutover, with Prince's OK).
- The real Vapi caller is not built: `ProviderCaller` blocks every call (`NO_VOICE_PROVIDER`). It is a cutover task that needs workflow 13's call payload read first. Shadow rows use a dry-run caller that reaches nobody.
- Scheduler job `voice_pump` (Wed-Fri 12:00-19:00 every 3 min) is seeded OFF and does nothing in n8n mode.

## Reminder engine: close-out, health, bounces, promises, silence, weekly report (slice 6)

All alerts are **dashboard only** (`GET /v1/engine/alerts`, dismiss with `POST /v1/engine/alerts/{id}/resolve`): nothing is posted to Cliq, email or SMS. Migration 0023 adds `engine_alerts` and `email_bounces`. Every job below is seeded OFF and does nothing while `wave4.reminders` is `n8n`.

- **Friday close-out** (`close_out`, Fri 19:15; n8n ran it at 17:00 but the last call window now ends 19:00, so 19:15 is my call D13 to confirm). Lists texts not sent, texts that failed, clients not called and clients called but not reached, then closes the cycle. Unsent texts and uncalled rows become `EXPIRED`, so nothing is retried after; Wednesday starts fresh.
- **Health check** (`health_check`, Mon-Sat 07:00-19:30 every 30 min). Reads the engine's own data: failed sends in 24 h (and "Insufficient funds" = Viber credit), failing engine jobs, rows stuck in sending, quota waiters from an earlier day, a kill switch that is ON, an unreadable kill switch. Alerts clear themselves. **Not wired yet (cutover): the provider probes** n8n had (SMS phone offline/battery, Twilio balance, Vapi credit/connect errors); they plug in as `probes` and need the provider credentials. No email/SMS digest is sent.
- **Bounce watch** (`bounce_watch`, daily 06:30). Reads delivery-failure notices from the accounting mailbox (read-only Gmail) and records each once. A bounced address is not used for reminders and its group appears in Contacts to Fix as BOUNCED until the address changes in Zoho. **Needs a Gmail token in the backend settings** (`GMAIL_*`); without it the job reports `gmail not configured`.
- **Broken-promise recheck** (`promise_recheck`, daily 09:00). A promise whose date has passed is checked against the backend's synced invoices: still overdue -> `broken` + an alert for AR (reminders resume by themselves); nothing overdue -> `kept`. A promise dated today still pauses reminders. It does not call Zoho live.
- **Silence watch** (`silence_watch`, daily 11:00), **detection only**. A real text with no reply after 3 days becomes a to-do for AR, after 6 days an urgent one. n8n's version (workflow 12) was never switched on and wrote an AI email itself; the engine sends nothing here. A dismissed to-do stays dismissed.
- **Weekly report** (`weekly_report`, Fri 19:30, after the close-out; n8n made it at 16:30). One line per invoice: aging, text and call outcome, promise, escalation, explanation. `GET /v1/engine/reports/weekly` (JSON) and `/reports/weekly.csv`. It is built from the frozen queue; it is not written to Google Sheets or emailed.

## Reminder engine: shadow comparison, readiness and the checklist (slice 8)

- `GET /v1/engine/shadow-compare` (read-only, any mode): this cycle's engine TEXT rows against n8n's `reminder_queue` as landed in `n8n_rows` (newest row per client in this cycle). Differences: only in n8n, only in the engine (with the engine's own reason), channel, amount (over PHP 0.50). It warns when the n8n copy is older than 24 hours; refresh it with the import tool first.
- `GET /v1/engine/readiness` (read-only): mode is shadow/core; the two latest closed cycles are clean (no row in PROCESSING / UNKNOWN / FAILED, no failed engine job inside the cycle); no urgent health alert; no kill switch on; all nine engine jobs switched on; outbound still locked. It also returns the manual items that only a person can confirm. It never switches anything: `explicit_go_required` is always true.
- Both are on the dashboard's Engine page (Reminders > Engine).
- The two-cycle shadow run cannot be done in advance: it takes two real weeks in shadow mode. Steps and order: `docs/cutover-checklist.md`.
