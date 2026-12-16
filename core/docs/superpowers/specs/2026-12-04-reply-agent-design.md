# Reply agent in the backend (LangGraph), no n8n

Approved by Prince 2026-12-04 ("yes builds it"). Same model as before (OPENAI_MODEL, default gpt-6.1-terra (gpt-5-mini until 11 Dec 2026)), same tools as the
n8n AR_Reply_Agent, no n8n dependency. Drafts only: nothing is sent while OUTBOUND_ENABLED is false.

Graph: load (prompt, handoff check) -> agent <-> tools (max 8 steps) -> guards -> draft stored (reply_drafts).
Tools: get_client_context, check_invoice_by_number, search_invoices_by_customer, search_payments_received,
check_credit_notes, get_invoice_line_items, get_payment_detail (read-only Zoho; another customer's data is filtered in code),
record_payment_promise, notify_ar_team (dashboard only), flag_account, submit_reply. No send_statement_email: the AR team
sends all documents, as the deployed n8n flow already forced.
Guards (code, not model): flags set from tools that really succeeded; text clean-up (dashes, links, "not on file", channel limit);
invoices outside this cycle's approval are never named (holding reply); AR handoff suppresses the reply.
API: POST /v1/agent/replies, GET /v1/agent/drafts, PATCH /v1/agent/drafts/{id} (approve/reject; never sends).
Not built yet: Gmail intake job, dashboard Drafts page, channel intake for SMS/Viber/WhatsApp, voice (Vapi), sending.
