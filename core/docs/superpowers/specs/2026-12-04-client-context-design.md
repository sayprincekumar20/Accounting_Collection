# Client context for the reply agents (A + B)

Status: DRAFT, waiting for Prince's approval. Nothing below is built yet.

## Why
Agents must answer a client's message correctly, using what happened in earlier weeks
(past promises, disputes, what was said), and must only deal with invoices Accounting
approved for the week. Today the n8n AR_Reply_Agent has a 2-turn memory, can write
promise/escalation history but cannot read it, and is not limited to approved invoices.

## Goals
- One backend call gives an agent everything it needs about one client, from exact records.
- Past weeks are stored in the backend: messages, promises, escalations, approvals.
- Escalations live in the dashboard (reference id, status, who handles). No Cliq post.
- B: agent can look up older messages by meaning (pgvector), not only the recent ones.

## Non-goals
- No sending of any message (OUTBOUND_ENABLED stays false). No writes to Zoho.
- No change to live n8n workflows without Prince's OK; the agent change is delivered as a draft.
- No separate vector database service.

## Anti-goals
- A stale amount or date recalled from old text and told to a client as current.
- An agent discussing or chasing invoices that were not approved this cycle.

## Approaches considered (Prince chose A with B)
- A: structured context pack in Postgres. Exact, simple. Chosen as the base.
- B: A plus pgvector for semantic recall of old messages. Chosen as a second phase.
- C: external vector DB. Rejected: new service, sync cost, no gain for ~250 clients.

## Design
Tables (Alembic 0014+):
- client_messages: id, client_id, company_key, channel, direction (in/out), body, subject,
  external_id (unique per channel, makes imports repeatable), occurred_at, cycle_start,
  invoice_numbers (jsonb), source (n8n_import/live).
- promises: id, client_id, promise_date, reason, channel, created_at, status (open/kept/broken/cancelled).
- escalations: id, ref (e.g. CLIENT-20261204-0952), client_id, channel, reason, summary text
  (five sections kept as text), status (open/in_progress/resolved), assigned_to, created_at, resolved_at.
- client_notes: client_id, note (rolling summary, <= 1200 chars), updated_at, generated_from (last message id).
- message_embeddings (phase B): message_id, embedding vector(1536), model.

Endpoints (API key protected, read-only toward Zoho):
- GET /v1/clients/{id}/context -> { scope (existing approved_scope), reply_context,
  open_promise, last_messages (10), history (last 3 cycles), escalations (open),
  note, similar (phase B, optional ?q=) }. Every amount is labelled with its as-of date.
- POST /v1/clients/{id}/messages, POST /v1/promises, POST /v1/escalations (agents/n8n write here).
- GET/PATCH /v1/escalations for the dashboard (new Escalations view).
- Backfill tool: python -m app.tools.import_n8n_history reads n8n conversation log (2WtfkEaHiBSzgItW),
  reply log (cxjlXPar6JXkQyfJ), promise history (JyGFOqTqI3QXHJbb), escalation history (ANfkZZDIrDuC4RjK).

Rolling note: rebuilt after each new inbound message from stored facts (promises kept/broken,
disputes, usual payment lag). Rule-based first; an LLM summary can replace it later.

Phase B: pgvector extension, embeddings created when a message is stored (provider and key
to be decided, off by default behind a switch), cosine search limited to that client_id.
Search hits are shown as "older message, may be out of date" and never as current figures.

Agent rules in the draft n8n change: call context first; discuss only scope.invoices;
for invoices outside scope give no chasing and say Accounting will follow up; take balances
only from scope/Zoho, never from similar messages.

## Constraints and risks
- Staging DB image is postgres:16-alpine, which has no pgvector. Phase B needs the
  pgvector/pgvector:pg16 image. Alpine to Debian changes libc collation, so the existing
  volume needs a REINDEX (or dump and restore) at the swap. Do this only with Prince's OK.
- Embeddings need an API key and send message text to the provider. Decision pending.
- Local test DB has no pgvector; B tests are skipped unless the extension exists.

## Left to the builder
Exact column types and indexes, pagination limits, the dashboard Escalations layout.

## Order
1 tables + import tool + endpoints (A)  2 dashboard Escalations view  3 context endpoint + note
4 n8n agent draft for approval  5 phase B (pgvector) after the image decision.
