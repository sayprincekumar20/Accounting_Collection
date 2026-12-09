# n8n accounting audit: Grace (calls) and the reply agent (text/email)

Read-only audit, 7 Dec 2026. Nothing was changed, sent or called. No secret is repeated here: the n8n workflows hold
hard-coded keys (Vapi, webhook secrets, TTS relay, Telerivet, a literal Authorization value). All of them are rotated at
cutover.

## 1. What Grace receives when she calls (exact payload)

Placed by `13_Voice_Channel_Workflow` (webhook `voice-reminder`, header secret) with a POST to Vapi `/call`:

- `assistantId` = "Grace (bilingual pilot)" (live version v11, gpt-4.1, Deepgram nova-3 Tagalog, custom Fish voice relay)
- `phoneNumberId` = "RGF Voice - PH" (shared number)
- `customer` = `{ number: "+63...", name: client_name (max 40 chars) }`
- `assistantOverrides.variableValues` (16 values, all text except `invoice_count`):

| Variable | Content (example values) |
|---|---|
| `greeting` | `Hi Maria, this is Grace from Rare Global Food.` Person's first name in proper case; if the name is a company, a role or junk: `Hi, this is Grace from Rare Global Food's accounts team.` |
| `client_id` | internal id (`NAME___email`), passed back by Grace in every tool call, never spoken |
| `client_name`, `contact_person` | company; contact FIRST name only (`Maria`, from `Maria Santos`) |
| `collection_amount` | total open balance, formatted `12,345.60` |
| `invoice_count`, `invoice_numbers` | `1`, `10001` |
| `invoice_list` | up to 15 lines: `Invoice 10001: balance PHP 12,345.60 · OVERDUE · due August 8, 2026 · not yet countered` (counter date shown as `countered <date>`; branch in brackets; `... and N more`) |
| `due_date` | earliest due date, readable |
| `credit_terms`, `credit_limit` | `Net 7`; `not on file` when 0 |
| `today_date`, `today_plus10` | Manila, e.g. `Thursday, November 19, 2026` and +10 days |
| `date_reference_table` | today, tomorrow, "this <weekday>" and "next <weekday>" for all 7 days, and "next week (no day given)" = next Friday |
| `trigger_source`, `requested_by` | `WEEKLY_AUTO` / `RETRY` / manual call; free text |

The Vapi assistant itself (prompt, voice, transcriber, tools, voicemail message, idle messages) lives at Vapi, not in n8n.
Its prompt uses only these variables as facts ("the ONLY facts you may use") and speaks the company as "Rair" and herself as
"Grayce" for the voice.

Grace's live tools (assistant v11): `record_payment_promise(promise_date, reason, client_id)`,
`notify_ar_team(summary, client_id)`, `flag_account(flag_note, client_id)`, `endCall`.
`send_statement_email` is NOT on the live assistant (it exists as an n8n workflow only). Grace answers statement requests with
"ipapadala po namin" plus `notify_ar_team`.

End of call: Vapi posts `end-of-call-report` (type, call id, endedReason, transcript, summary, customer, and
`call.assistantOverrides.variableValues`) to the assistant's server URL.

## 2. What the text reply agent receives

`AR_Reply_Agent` input (same for SMS, Viber, WhatsApp, Email): `client_id`, `client_name`, `collection_amount`,
`invoice_numbers`, `channel`, `reply_text`, `has_attachment`, `attachment_url`, `handoff_mode`
(plus `trigger_type` for the proactive follow-up notice).

- SMS/Viber: the raw message. Viber replies are answered only for a client we sent Viber to.
- Email: `FROM: name <email>` + `NEW MESSAGE (written now by the sender):` + `EARLIER MESSAGES QUOTED BELOW IT (context only ...)`,
  quoted part cut at 2500 chars. Attachments: filename only.
- `handoff_mode` is true when AR already has the client this cycle (`ar_handoff_until`), or the email is not on one of our
  reminder threads. Then nothing is sent: AR replies.
- Output: `reply_text, notified_ar, promise_recorded, attach_statement, statement_emailed, pdf_file_id, pdf_export_url, summary`.
  Email replies never carry attachments any more (AR sends all documents).
- Agent error: a safe holding reply, or nothing when handoff is on.
- Last real run (6 Dec, the test account): "I will pay 4000 on Friday" -> promise recorded for 11 Dec, no AR notice. Correct.

## 3. Coverage: core against n8n

Covered and matching: all 30 reply scenarios in the prompt; channel limits (150/300/600); invoice-scope guard; Gmail rules
(bounce, own staff, own forward, reminder-thread silence, client by email then thread); SMS/Viber/WhatsApp inbound with secret
checks and de-duplication; the three voice tools with the same 10-day window and the same tool replies; end-of-call report
(transcript log, promise/escalation flags, the AI safety-net follow-up check, the not-reached outcome list, silence with no
customer speech); text-before-call; promise pause; AR alert when a client cannot be reached (dashboard only).
Deliberate changes Prince approved: call windows 12:00-18:00 Wed-Fri, second call about 2 h later, 100 per channel per day.

## 4. Gaps found, and what was done (7 Dec decisions)

1. **Escalation now pauses the rest of the week.** Any escalation raised this cycle (open or already handled by AR) suppresses
   that client's remaining text and call (`ESCALATION`), until the next Wednesday cycle, as n8n's `ar_handoff_until` did.
   Anything the agent could not handle goes to the escalation list. The reply agent also stays silent on that client for the
   whole cycle, even after AR marks the case resolved (AR answers by hand in the same thread, as n8n did); it speaks again from
   the next cycle's reminder.
2. **Business closed** is kept as a promise (up to 30 days, other promises stay at 10), AND escalated to AR, with the date and
   what the client said stored in the case. A flag note that says the business is closed also escalates. Voice and text agents.
3. **AR sees Grace's own words:** the escalation reason is her summary (first 300 chars; full text kept in the summary).
   Several tool calls in one conversation (promise + notify + flag) merge into one case (30-minute window).
4. **Voice tool secret:** still a cutover step (set `VOICE_WEBHOOK_SECRET`, add the `x-vapi-secret` header on each Vapi tool).
5. **Vapi call placer built, locked.** `senders/vapi.py` + `ProviderCaller`; sends the 16 variables above; blocked by
   `OUTBOUND_LOCKED` and `NO_VOICE_PROVIDER` unless `OUTBOUND_ENABLED` and `VAPI_API_KEY`, `VAPI_ASSISTANT_ID`,
   `VAPI_PHONE_NUMBER_ID` are all set. The snapshot now carries counter date and credit terms; the credit limit is not synced
   from Zoho, so Grace is told "not on file" (as in the n8n data today).
6. **Callbacks to the outbound number:** not built (explained to Prince; needs his go-ahead, Vapi number setting stays at n8n
   until cutover).
7. **`flag_account` from a call** keeps the flag row; a "closed" note also opens an escalation.
8. **Agent-error holding text** was different in n8n (email: "I'm connecting you with our accounts team, who will follow up
   shortly."). Prince confirmed (7 Dec) one wording for every channel, as core already uses: "Thank you for your message. Our
   Accounts Receivable team will follow up shortly." No change needed.

## 5. Cutover list from this audit (only with Prince's permission)

Repoint at Vapi: the 3 tool URLs and their secret, the assistant's end-of-call server URL, the shared number's server URL.
Telerivet and Twilio inbound webhooks. Rotate every hard-coded key listed in the note at the top.

## 6. Other things seen in the logs

- No Grace call has gone out since 19 Nov (last call: busy, retry also unanswered, reported to AR).
- 2 Dec 01:30: five statement-PDF runs failed on a Google Drive request-rate limit. Core builds statements itself, so it does not
  depend on Drive.
- Hourly failures (403) on a wet-market scrape workflow and a broken Cliq message on the lead-gen call webhook are lead-gen, not
  accounting.
