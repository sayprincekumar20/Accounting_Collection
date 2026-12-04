# Proposed change to the n8n AR_Reply_Agent (NOT APPLIED, waiting for Prince's OK)

Workflow ids: AR_Reply_Agent `1H7yswBbw3aR5vCu`, Record Payment Promise `w0FdsY1aqRFV4OAi`, Log Escalation `SlWKIoWxG8OZisdK`.
Nothing here has been changed in n8n. Test only on ZOHO FORM TEST ACCOUNT when applied.

## 1. New tool: get_client_context
HTTP GET `{CORE_URL}/v1/clients/{{client_id}}/context`, header `X-API-Key` from an n8n credential
(not typed into the node). Replaces `get_client_account` as the first call. Returns scope (only invoices
Accounting approved this cycle, with their channels), open promise, last 10 messages, last 3 cycles, open
escalations and a short note. Every amount carries `as_of`; an amount from an earlier cycle is marked stale.

## 2. Prompt rules to add (top of the system prompt)
- Call get_client_context first, every turn.
- Talk only about invoices in `scope.invoices`. For any other invoice: do not chase, do not state a balance, say the
  accounts team will follow up.
- `scope.pdf_only` (5+ branches): never offer text or call; documents come from the AR team.
- Use `last_messages`, `open_promise` and `history` to continue the conversation (do not ask again for what the client
  already said). Take amounts and due dates only from `scope` or live Zoho, never from message text.
- If `reply_context.source` is `earlier_cycle`, check the current balance in Zoho before stating an amount.

## 3. Write-backs (after the real tool call, as today)
- record_payment_promise: after saving the n8n row, POST `/v1/promises` {client_id, promise_date, reason, channel}.
- notify_ar_team: POST `/v1/escalations` {client_id, channel, reason, summary = the five-section text}; the returned
  `ref` goes into the reply log. Remove the disabled `Post To Cliq` node: escalations are shown in the dashboard only.
- Every inbound and outbound message: POST `/v1/clients/{id}/messages` (external_id = Gmail message id).

## 4. Not changed
Memory window (2), Sanitize Reply Text, handoff_mode rule, Format Agent Output skip logic, PDF lookup.

## 5. Before applying
Import history first: `python -m app.tools.import_n8n --tables conversations,promise_history,escalations` then
`python -m app.tools.import_n8n_history --dry-run`. Staging must run the 0014 migration (redeploy).
