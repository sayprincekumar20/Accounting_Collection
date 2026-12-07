# Reminder engine cutover checklist (n8n -> backend)

Rules that never change: the backend never writes to Zoho; test only on ZOHO FORM TEST ACCOUNT until Prince says otherwise; no
provider webhook or n8n workflow is touched without Prince's OK; outbound (`OUTBOUND_ENABLED`) stays false until step 9, which
is Prince's decision alone. "OK" below means Prince said yes for that step.

## A. Prepare (nothing reaches a client)
1. Redeploy staging so migrations 0019-0023 run. Run a Zoho sync so `Bill_to_parent` fills. Run `python -m app.tools.check_zoho_fields`.
2. `POST /v1/engine/cycles/build {"dry_run": true}`; read the texts with `/v1/engine/queue/{id}/preview`. Fix what Contacts to Fix lists.
3. Confirm with Prince: job times (`text_release`, `quota_release`, `voice_pump`), the 19:15 close-out (D13), the fallback text wording, whether `JACKSON LIM` means a salesperson flag.
4. Build the cutover-only pieces (each is its own small task, tested on a test number only): the real Vapi caller (read workflow 13's payload first), file sending for Viber / WhatsApp / email (statement as a file, never a link), translators for provider receipts (Telerivet, Promotexter, Twilio) and the Vapi end-of-call webhook, the provider health probes, the Gmail token for bounces.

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
10. Roll back = kill switch, `wave4.reminders` back to `n8n`, `OUTBOUND_ENABLED=false`, resume the n8n workflows.

## D. Retire n8n
11. After two live cycles with no n8n traffic: archive the accounting workflows one at a time (docs/cutover.md stage 4), remove `N8N_*` variables and the import / mirror code.

## Secrets to rotate at cutover (values are never written here)
Every key that was hard-coded in n8n workflows (Cliq, Vapi, Twilio, Telerivet), any key pasted in chat, `ZOHO_EVENTS_SECRET`, the Vapi webhook secret, Telerivet service secrets, the GitHub token in the git remote.

## What the engine will not do, by design
No automatic third call; no reminder to a client with an open promise; no link to a statement (a file only); no more than 100 messages per channel per day; no Zoho recheck before sending; nothing posted to Cliq.
