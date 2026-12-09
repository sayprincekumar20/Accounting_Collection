# Reminder engine cutover checklist (n8n -> backend)

Rules that never change: the backend never writes to Zoho; test only on ZOHO FORM TEST ACCOUNT until Prince says otherwise; no
provider webhook or n8n workflow is touched without Prince's OK; outbound (`OUTBOUND_ENABLED`) stays false until step 9, which
is Prince's decision alone. "OK" below means Prince said yes for that step.

## A. Prepare (nothing reaches a client)
1. Redeploy staging so migrations 0019-0023 run. Run a Zoho sync so `Bill_to_parent` fills. Run `python -m app.tools.check_zoho_fields`.
2. `POST /v1/engine/cycles/build {"dry_run": true}`; read the texts with `/v1/engine/queue/{id}/preview`. Fix what Contacts to Fix lists.
3. Confirm with Prince: job times (`text_release`, `quota_release`, `voice_pump`), the 19:15 close-out (D13), the fallback text wording, whether `JACKSON LIM` means a salesperson flag.
4. Cutover-only pieces: all BUILT and locked behind `OUTBOUND_ENABLED` (still to do at go-live, each with Prince's OK):
   - Vapi caller (`VAPI_API_KEY`, `VAPI_ASSISTANT_ID`, `VAPI_PHONE_NUMBER_ID`, `VOICE_WEBHOOK_SECRET`): set the tool-secret header on Grace's tools and point the end-of-call URL at `/v1/webhooks/voice/end-of-call`.
   - Provider receipts: Telerivet `send_status` on `/v1/webhooks/sms`; Twilio status callback on `/v1/webhooks/whatsapp/status`. Repoint only at cutover.
   - Callbacks to the outbound number: point the Vapi number's Server URL at `/v1/webhooks/voice/callback` (replaces n8n's callback router); needs the same `x-vapi-secret`. AR sees a dashboard alert and the caller gets one SMS per 6 hours. Lead callers are not handled here (the leads system keeps its own).
   - Statement as a file: Viber inline media (5 MB limit), email attachment, WhatsApp through a signed 30-minute address (needs `PUBLIC_BASE_URL` and `SERVICE_API_KEY`). No confirmed statement = row blocked, never a link.
   - Health probes (Telerivet phone, Twilio balance, Vapi key and assistant, Gmail token) run in `health_check`; read-only.
   - Gmail token: `python -m app.tools.gmail_token` (link, then code, then `check`), set `GMAIL_REFRESH_TOKEN`.
   - Statement PDF at approval: with `wave2.statements` on `core`, approving a client makes its PDF from the ticked invoices (no weekly PDF run, no n8n request), keeps it on the server and copies it to Google Drive. Drive setup: `python -m app.tools.gmail_token drive` (link, then code), set `GDRIVE_REFRESH_TOKEN` and `GDRIVE_FOLDER_ID`, redeploy, then `python -m app.tools.gdrive_check`. A Drive failure never blocks an approval; it shows as a warning.
   - Weekly Contacts-to-Fix spreadsheet: job `weekly_fix_csv` (Tuesday 16:00 Manila, switched off). Set `AR_REPORT_EMAIL`; until outbound opens, AR only sees the dashboard alert.

## B. Shadow run (two clean weeks)
5. With OK: set `wave4.reminders` to `shadow`, set `ENGINE_SCHEDULER_ENABLED=true` on staging, switch ON the jobs `health_check`, `bounce_watch`, `promise_recheck`, `silence_watch`, `close_out`, `weekly_report` (they read and record only; texts and calls stay dry-run).
6. Each week, Wed to Fri: build the cycle (real build, shadow), then on Wednesday after the n8n queue exists run the n8n import (the one step that reads n8n) and open Reminders > Engine:
   - **Engine versus n8n** lists every client one side would contact and the other would not, or with another channel or amount. AR accepts each difference as intended (e.g. new Bill-to-parent grouping) or it is fixed.
   - **Alerts** must hold nothing urgent; Friday 19:15 the close-out lists who was not reached.
   - **Ready to go live?** counts clean closed cycles: a cycle is clean when it is closed, has no row stuck in PROCESSING / UNKNOWN / FAILED and no failed engine job.
7. Two clean cycles in a row make the first automatic check pass. That is not a go: it only means Prince can review.

## C. Go live (Prince's explicit go, in this order)
8. Production backend deployed and healthy; secrets rotated (list below); dashboard `CORE_URL` points at it; provider webhooks forwarded (docs/cutover.md stage 2).
9. In one sitting, with Prince present: pause the n8n reminder, voice-pump and close-out workflows, set `wave4.reminders` to `core`, switch ON `text_release`, `quota_release`, `voice_pump`, then set `OUTBOUND_ENABLED=true` last. First live cycle: watch the Engine page; the kill switch (STOP EVERYTHING) is one click.
   Commands (rgf-core Terminal): `python -m app.tools.switch set KEY core --by "NAME" --confirm-live` for `wave1.escalations`, `wave1.logs`, `wave3.messages`, then `wave4.reminders`; `python -m app.tools.jobs on JOB --by "NAME"` for `queue_build` (every 5 min: an approval moves its rows to PENDING by itself), `text_release` (add `--every 10` to send soon after approval), `quota_release`, `voice_pump` (and `python -m app.tools.jobs list` to see them); `ENGINE_SCHEDULER_ENABLED=true` in Dokploy; `OUTBOUND_ENABLED=true` last.
10. Roll back = kill switch, `wave4.reminders` back to `n8n`, `OUTBOUND_ENABLED=false`, resume the n8n workflows.

## D. Retire n8n
11. After two live cycles with no n8n traffic: archive the accounting workflows one at a time (docs/cutover.md stage 4), remove `N8N_*` variables and the import / mirror code.

## Secrets to rotate at cutover (values are never written here)
Every key that was hard-coded in n8n workflows (Cliq, Vapi, Twilio, Telerivet), any key pasted in chat, `ZOHO_EVENTS_SECRET`, the Vapi webhook secret, Telerivet service secrets, the GitHub token in the git remote.

## What the engine will not do, by design
No automatic third call; no reminder to a client with an open promise; no link to a statement (a file only); no more than 100 messages per channel per day; no Zoho recheck before sending; nothing posted to Cliq.
