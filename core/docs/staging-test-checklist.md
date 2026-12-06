# Staging test checklist (test account only)

Run on `rgf-core-staging` with `OUTBOUND_ENABLED` locked (it is fixed to false there). Use only **ZOHO FORM TEST ACCOUNT**.
The automatic tests (`tests/test_end_to_end.py`) already prove each path with fake providers; this list proves the real settings.

1. `python -m app.tools.check_env` → every group ok (the outbound lock shows ON).
2. `python -m app.tools.check_viber --phone <test phone>` → the AR group exists; the test contact is in it.
3. Send a message from the test phone on each channel (SMS, Viber, WhatsApp) and an email on a reminder thread.
   Expect: the message appears in Messages on `dashboard-staging` (when `wave3.messages` is `core`), the answer is
   kept as "Not sent: outbound sending is locked", and nothing reaches the phone or inbox.
4. Ask for a person ("I want to talk to someone") → an escalation appears; a second message gets no automatic answer.
5. Switch `wave3.messages` back to `n8n` → Messages shows the n8n data again (rollback works).
6. Only when you decide to test sending: that is a separate, explicit step (unlock a single test deployment, never staging
   by editing the compose file without telling me). Nothing here sends.
