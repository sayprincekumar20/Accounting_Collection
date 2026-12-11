# Client conversations Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** One conversation per client, built by the backend from its stored record, shown on the Clients page and on a new
by-client Messages inbox, with AR replies recorded and limited to the client's contacts on file.

**Architecture:** core builds the timeline (`app/domain/timeline.py`) from client_messages, reminder attempts, promises,
escalations and reply drafts, keyed by company; two read endpoints serve it. The dashboard proxies them, renders one
`ConversationView` used by both pages, and its send routes check the recipient and record each AR reply in core.

**Tech Stack:** FastAPI + SQLAlchemy 2 + Alembic (core); TanStack Start + React Query + Vitest (dashboard).

**Spec:** `docs/superpowers/specs/2026-12-11-client-conversations-design.md`

## Global Constraints

- The backend never writes to Zoho. New core writes: only the `author` / `sent_by` fields and AR reply records.
- No new sending path in the backend; AR replies still go through `/api/{gmail,sms,viber,whatsapp}-send`.
- AR replies go only to a phone or email on file for a client (email may also go to `@rareglobalfood.com` addresses).
- AR replies are sent whatever OUTBOUND_ENABLED says, and recorded with `author="ar"` and `sent_by`.
- Match by company key (`company_key(client_id)`), never by phone digits or name, in the timeline.
- Active means: promise status `open` and reason `payment_promise`; escalation status `open` or `in_progress`.
- Checks: dashboard `npm run lint` (0), `typecheck`, `test`, `build`; core `ruff check . && ruff format --check . && pytest`.

## Review Focus

1. A client sharing a phone with another client: the timeline shows only its own company's events (Task 3 test).
2. A recording call to core that fails after the provider sent: the send still answers success (Task 4 test).
3. An email reply that adds a cc outside the client and outside @rareglobalfood.com: refused before sending (Task 4 test).
4. A conversation with an investigation hold only: no "active promise" anywhere, shown as "on hold, verifying" (Task 1, 3).
5. A client with no stored messages yet (only reminders): the timeline still lists the reminders and the "now" block (Task 3).

---

### Task 1: Promise status everywhere

**Files:**
- Modify: `core/app/domain/compat_rows.py` (`promise_row`), `core/tests/test_compat_api.py`
- Create: `src/lib/promise-state.ts`; Test: `tests/promise-state.test.ts`
- Modify: `src/lib/batch-report.ts` (`clientOutcome` promise pick), `src/routes/api/gmail-threads-list.ts`,
  `src/routes/api/{sms,viber,whatsapp}-conversations.ts`, `src/routes/{email,sms,viber,whatsapp,voice}.tsx` (badges),
  `src/routes/api/client-snapshot.ts`

**Interfaces:**
- Produces: `promise_row` adds `"status"`; `isActivePromise(p: {status?: string; reason?: string}): boolean`;
  `isHold(p): boolean`; `isActiveEscalation(e: {status?: string}): boolean` in `src/lib/promise-state.ts`.

- [ ] Test (core): `test_promise_rows_carry_their_status` — a cancelled promise row has `status == "cancelled"`.
- [ ] Test (dashboard): `isActivePromise({status:"open",reason:"payment_promise"})` true; cancelled false; open
  `investigation_hold` false and `isHold` true; missing status (old n8n rows) with reason payment_promise → true.
  `isActiveEscalation({status:"DONE"})` false, `"resolved"` false, `"OPEN"`/`"in_progress"`/`""` true.
- [ ] Run both; expect FAIL. Implement; expect PASS.
- [ ] Use the helpers: batch report promise pick, the badge/`promise_recorded`/`notified_ar` flags of the five channel
  routes and pages, and client snapshot only consider active rows. Test: batch report with a cancelled promise has
  empty `ptp_date` (`tests/batch-report.test.ts`).
- [ ] Full checks; commit `Promises and escalations: only active ones count`.

### Task 2: Who wrote each stored message

**Files:**
- Create: `core/migrations/versions/0028_message_author.py`
- Modify: `core/app/models.py` (`ClientMessage.author: str | None (12)`, `sent_by: str (80, default "")`),
  `core/app/services/context.py` (`add_message` passes `author`, `sent_by`), `core/app/api/context.py` (`MessageIn`
  adds `author: Literal["client","reminder","ai","ar","grace","system"] | None`, `sent_by: str` max 80),
  `core/app/agent/service.py` (sent reply → `author="ai"`), `core/app/agent/voice.py` (transcript → `author="grace"`),
  inbound stores in `service.py` → `author="client"`; head-revision test → 0028.
- Test: `core/tests/test_message_author.py`

**Interfaces:**
- Produces: `author_of(m: ClientMessage) -> str`: `m.author` if set; else `in`+voice → grace; `in` → client;
  `source=="ar"` → ar; body matches `^(overdue balance reminder|hi .*overdue|good day.*overdue)` (case-insensitive) →
  reminder; else ai. Lives in `core/app/domain/timeline.py`.

- [ ] Tests: POST `/v1/clients/{id}/messages` with `author="ar", sent_by="Joanna"` stores both; `author_of` rules
  for an imported outbound reminder text, an imported AI answer, a voice transcript; migration upgrades.
- [ ] FAIL → implement → PASS; commit `Messages record who wrote them`.

### Task 3: The timeline and conversation list (core)

**Files:**
- Create: `core/app/domain/timeline.py`, `core/app/api/conversations.py` (router registered in `app/main.py`)
- Test: `core/tests/test_timeline.py`

**Interfaces:**
- Produces: `build_timeline(session, client_id: str, *, channel: str | None = None, limit: int = 500) -> dict` →
  `{"client_id", "events": [{"at","kind","channel","author","text","status","ref","detail"}], "now": {"active_promise",
  "holds","open_escalations","waiting_since","drafts_waiting","last_failed_send"}}`; kinds `reminder|client|ai|ai_draft|
  ar|call|escalation|promise`; events oldest first, newest `limit`.
- `GET /v1/clients/{client_id}/timeline?channel=&limit=`; `GET /v1/conversations?state=waiting|escalated|drafts|promised|failed&channel=&q=`
  → `{"items":[{"client_id","client_name","last":{event},"waiting_since","open_escalations","active_promise","drafts_waiting","last_failed_send"}],"counts":{state:n}}`, one item per company, newest activity first, waiting first when `state=waiting`.
- Rules: reminder events from `ReminderAttempt` joined to its queue row (company of `group_key`), `dry_run` false, outcomes
  SENT/DELIVERED/UNKNOWN/FAILED; `waiting_since` = time of the latest `client` event when no `ai`/`ar`/`reminder` event
  follows it; promise status as stored, hold reason → `status="hold"`; escalation `detail` = ar_note and resolved_by/at.

- Draft review: `POST /v1/agent/drafts/{id}/review` body `{"status": "rejected" | "sent", "by": str}` sets status,
  reviewed_by, reviewed_at (no sending).

- [ ] Tests: two clients sharing a phone → each timeline only its company; cancelled promise appears with status
  cancelled and `now.active_promise` null; a resolved escalation listed but `open_escalations == 0`; client message then
  AI reply → `waiting_since` null; client message last → `waiting_since` = its time; reminders only → events and `now`;
  conversations list counts by company, `state=waiting` filter; draft status `draft` counted in `drafts_waiting`.
- [ ] FAIL → implement → PASS; ruff; commit `Backend builds each client's conversation`.

### Task 4: AR replies: on-file check and recording

**Files:**
- Create: `src/lib/reply-record.ts`; Test: `tests/reply-record.test.ts`
- Modify: `src/routes/api/{gmail-send,sms-send,viber-send,whatsapp-send}.ts`,
  `src/components/collections/ReplyComposer.tsx` (new optional prop `clientId`, sends `client_id` and `sent_by` =
  `getHandlerName()`)

**Interfaces:**
- Produces: `findRecipientClient(input: {clientId?: string; phone?: string; emails?: string[]}) ->
  Promise<{ client_id: string } | { error: string }>` (phone match: last 10 digits equal a client's phone; email: every
  address is a client email on file or ends with `@rareglobalfood.com`, at least one is the client's);
  `recordArReply(r: {client_id; channel; text; subject?; thread_id?; external_id?; files?: string[]; sent_by; ok: boolean;
  error?: string}) -> Promise<void>` (POST core `/v1/clients/{id}/messages`, `direction:"out"`, `author:"ar"`,
  `source:"ar"`; never throws, logs on failure).

- [ ] Tests: SMS to a number on file → sent and recorded with sent_by; to an unknown number → 403, provider not called;
  email with a cc to an outside address → 403; core recording fails → send still 200; provider fails → error returned and
  nothing recorded; a reply started from a draft passes `draft_id` and core marks that draft `sent` (Task 3 endpoint).
- [ ] FAIL → implement → PASS; commit `AR replies: only to contacts on file, and recorded`.

### Task 5: Clients page conversation

**Files:**
- Create: `src/routes/api/client-conversation.ts` (GET `?client_id=` → core timeline), `src/components/conversation/ConversationView.tsx`,
  `src/lib/conversation.ts` (types + `eventLabel(e)`), Test: `tests/conversation-view-ui.test.ts`
- Modify: `src/routes/clients.$clientId.tsx` (replace the old timeline with `ConversationView`; promise card: active
  count with kept/broken/cancelled apart; invoice table from `/api/client-snapshot` invoices)

**Interfaces:**
- Consumes: Task 3 timeline shape.
- Produces: `<ConversationView clientId compact? />` with day groups, channel filter, author labels
  `Reminder|Client|AI answer|AI draft|AR|Grace|Escalation|Promise`, status text, file chips, "Use as reply" on drafts
  (fills the composer), a "Now" line, and the `ReplyComposer` at the bottom with `clientId` and the last channel.

- [ ] Tests: renders labels and statuses for each kind; a cancelled promise shows "Cancelled"; no empty bubble for a
  file-only message; channel filter hides other channels; "Use as reply" puts the draft text in the composer.
- [ ] FAIL → implement → PASS; commit `Clients page: the client's whole conversation`.

### Task 6: Messages inbox by client

**Files:**
- Create: `src/routes/api/conversations.ts` (GET → core `/v1/conversations`), `src/routes/conversations.tsx`,
  Test: `tests/conversations-page-ui.test.ts`
- Modify: `src/lib/nav-groups.ts` (Messages group: first tab "All clients" → `/conversations`, menu entry goes there),
  `tests/nav-groups.test.ts`

**Interfaces:**
- Consumes: Task 3 list shape; Task 5 `ConversationView`.
- Produces: page with cards (Waiting for AR, Open escalations, AI drafts, Active promises, Failed sends — counts of
  clients, click filters), channel filter, search, rows (client, last message author/channel/preview, status, waiting
  time), side panel `ConversationView` on click.

- [ ] Tests: one row per client; sorted waiting first; card click filters; clicking a row opens the side panel.
- [ ] FAIL → implement → PASS; full checks (lint 0, typecheck, tests, build, core suite); commit
  `Messages: all clients in one inbox`.
- [ ] Self-review of the whole branch against the spec; PR; tell Prince to redeploy rgf-core and the dashboard.
