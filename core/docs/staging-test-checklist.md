# Staging test checklist (nothing here contacts anyone)

Run on `rgf-core-staging` and `dashboard-staging`. Outbound stays locked (`OUTBOUND_ENABLED=false`) for every step. Tick each
line; anything that does not match goes to Claude with the exact message shown.

## 1. After a redeploy
- [ ] Core starts and `alembic` reports head `0024` (the compose migrate step finishes without error).
- [ ] `python -m app.tools.check_env`: every line ok, except values you have not set on purpose (e.g. `PUBLIC_BASE_URL`, `AR_REPORT_EMAIL`).
- [ ] Dashboard login works; Reminders > Engine opens.

## 2. Engine page (dry run)
- [ ] Build a dry-run cycle. Rows appear; open a few previews and read the wording.
- [ ] Contacts to fix shows labels, accounts involved and how to fix; Download CSV opens in Excel with 6 columns.
- [ ] Counts are about 94 no contact, 16 no mobile, 2 loops, dropping as AR fixes Zoho (after the next Zoho sync).
- [ ] Nothing says SENT with a real provider id: every row is dry-run only.

## 3. Alerts (provider health)
- [ ] With Telerivet, Twilio, Vapi, Gmail settings filled, run the `health_check` job once (Engine > jobs). No urgent alert appears for a healthy provider.
- [ ] Unplug test: temporarily blank `VAPI_ASSISTANT_ID` in Dokploy, redeploy, run `health_check`: an urgent Vapi alert appears. Restore it and the alert resolves on the next run.
- [ ] Gmail: `python -m app.tools.gmail_token check` says the token works (or make a new one first).

## 4. Webhooks (use the test account only; do not repoint Telerivet, Twilio or Vapi yet)
- [ ] `python -m app.tools.simulate_inbound` with the test number: a reply DRAFT is created, nothing is sent.
- [ ] Callback endpoint, locked: post an assistant-request test body to `/v1/webhooks/voice/callback` with the `x-vapi-secret` header. Expect the notice JSON, a Callback alert on the dashboard, and `SMS_LOCKED` in the log, with no SMS sent.
- [ ] A wrong secret gets 403 on every webhook.

## 5. Escalation silence
- [ ] On the test account: escalate a conversation, then run `try_reply` on the same thread. No reply is drafted while the escalation is open or after it is resolved (whole cycle). A fresh reminder cycle makes the agent active again.

## 6. Statement files (shadow only)
- [ ] Confirm a statement for the test account. In the dry-run queue the Viber, WhatsApp and email rows reference it by statement id.
- [ ] A row for a client with no confirmed statement shows BLOCKED (NO_STATEMENT), never a link.

## 7. Weekly CSV
- [ ] Switch `weekly_fix_csv` on, run it once. A "Contacts to fix: N problem(s)" alert appears; no email (outbound locked). Switch it off again.

## Stop and tell Claude if
Any row shows a real provider id, any message reaches a phone or inbox, or an alert says outbound is open.
