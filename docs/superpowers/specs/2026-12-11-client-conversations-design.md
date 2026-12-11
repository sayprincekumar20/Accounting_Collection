# Client conversations: one story per client on Clients and Messages

Dec 11, 2026 · for Prince's approval

## Why

The AR team and the Accounting manager need to follow each client from reminder to reply, AI answer, escalation, AR's
answer and payment, in one place, and to see at a glance who is waiting for an answer. Today:

- The client page timeline pulls SMS and Viber by phone number and email by name, so other clients' messages appear
  (Cavallino Inc. and "Test Client" on ZOHO FORM TEST ACCOUNT), WhatsApp is missing, and every outgoing message looks the
  same ("Sent").
- Messages shows one row per Gmail thread and copies the client's latest promise and escalation onto every row, whatever
  their status (cancelled promises and resolved escalations still show as active). The cards count threads, not clients.
- AI reply drafts are visible nowhere on these pages.
- AR's manual replies go straight to Telerivet, Twilio or Gmail: not recorded, author unknown, any phone number accepted.
- The compat promise rows carry no status, so cancelled promises and investigation holds count as promises.

Sending is live (OUTBOUND_ENABLED=true since Dec 11), so these screens are now where the team works every day.

## Goals

1. One conversation per client, across Email, SMS, Viber, WhatsApp and calls, built from the backend's stored record and
   matched by company, never by phone digits or name.
2. Every line says who spoke (reminder, client, AI answer, AI draft, AR, Grace, escalation, promise), on which channel,
   when, and its status now.
3. Only what is active is shown as active: an open promise, an unresolved escalation, a client waiting for an answer.
4. AR answers on the same conversation; every AR reply is recorded with who sent it, and goes only to the client's own
   numbers and addresses on file.
5. Messages shows one row per client, with how long the client has waited, and opens the same conversation.

## Non-goals (this round)

- Personal sign-in and roles (the review's P1 #2): a separate project. "Who sent" is the name typed on the page, as today.
- Conversation owner, unread state, internal notes, saved views, reply templates, aging and sorting on the client list.
- Editing client data (Zoho stays the only source).

## Anti-goals

- A client's conversation showing another client's message.
- A badge saying "promised" or "escalated" for something cancelled or resolved.
- A reply from the dashboard that leaves no record.

## Approaches considered

| | What | Trade-off |
| --- | --- | --- |
| A. Fix the five channel pages | Keep per-channel pages; fix badges, record replies, show drafts per channel | Least change; a client's story stays split across tabs |
| **B. One conversation per client (chosen)** | Backend builds each client's timeline; Clients page shows it; Messages lists clients and opens the same view | Most useful for AR and the manager; needs one new backend endpoint and the reply recording |
| C. Keep reading providers, merge in the browser | Join Telerivet, Twilio, Gmail and Vapi logs per client in the page | No backend change, but keeps phone/name matching, the 200-message cap and the slow page |

Prince chose B on Dec 11.

## Design

### 1. Backend: the client's timeline

`GET /v1/clients/{client_id}/timeline?channel=&before=&limit=` (read-only), for the client's **company** (company key), so
history survives a contact change. Events, newest last, each with `at`, `kind`, `channel`, `author`, `text`, `status`, `ref`:

| kind | from | status shown |
| --- | --- | --- |
| reminder | reminder attempts that went out (not dry runs), with the statement version attached | sent / delivered / failed / fallback |
| client | inbound client messages (all channels, files as names) | — |
| ai | outbound replies the agent sent | sent / failed |
| ai_draft | reply drafts | waiting for AR / sent / rejected / suppressed |
| ar | AR replies recorded by the new send path (below) | sent / failed, sent by |
| call | Grace's calls: outcome, duration, summary | answered / not reached / failed |
| escalation | escalations: reason, what the client wrote | open / in progress / resolved (by whom, when, AR note) |
| promise | promises: date, amount, reason | open / kept / broken / cancelled; holds shown as "on hold, verifying" |

Plus a `now` block: amount overdue and due date, active promise (open only), open escalations, `waiting_since` (the client
wrote last and nobody answered), drafts waiting.

`GET /v1/conversations?channel=&state=&q=` lists clients with a conversation, one row per client: last event, its channel
and author, `waiting_since`, open escalations, active promise, drafts waiting, last failed send. Counts by client.

Data already stored: client messages, reminder attempts, promises (with status), escalations (with status, handler),
reply drafts, call attempts. To add: an `author` on stored messages (client / reminder / ai / ar / grace / system) and
`sent_by` for AR, so authorship is recorded, not guessed from wording.

### 2. Recording AR replies

The dashboard's send routes (Email, SMS, Viber, WhatsApp) first check that the recipient is on file for that client, send
through the provider as today, then record the message in the backend (`author=ar`, `sent_by`, channel, text, file names,
provider id, thread id for email). A send that fails is recorded as failed. Recording never blocks a send that already
went out; a record that fails is retried and logged.

AR replies go out even when OUTBOUND_ENABLED is false (a person answering on purpose), but only to the client's own
numbers and addresses on file. **To confirm with Prince.**

### 3. Clients page (one client)

Keeps today's layout (summary cards, conversation in the middle, account details on the right):

- "Now" line: overdue amount and due date, active promise, open escalations, waiting for an answer since, drafts waiting.
- Promise card: active count, with kept / broken / cancelled apart. Header badge only for an open promise.
- Conversation: the backend timeline, grouped by day, filter by channel, each line labelled by author with channel, time
  and status; files as chips (no empty bubbles); escalations and promises at the moment they happened with their outcome;
  AI drafts inline with "Use as reply" and "Dismiss".
- Reply box at the bottom: channel defaults to the client's last channel; the existing ReplyComposer (rich email, files,
  WhatsApp 24-hour rule) sends through the recording path.
- Invoice table (number, date, due, days overdue, balance, status) instead of a line of numbers.

### 4. Messages page (all clients)

- One row per client: client, last message (author, channel, preview), status (waiting since, open escalation, AI draft
  waiting, active promise, bounced / failed), when.
- Cards count clients and filter the list: Waiting for AR, Open escalations, AI drafts, Active promises, Failed sends.
- Channel tabs become a filter (last message on that channel); Voice keeps its call list (recordings); Notifications stays.
- Sorted by waiting time first, then last activity.
- Clicking a client opens the same conversation in a side panel, with the reply box.

### 5. Fixes that go with it

- Compat promise rows carry `status`; batch reports, Overview and badges count only open or kept promises to pay, and
  show holds as holds.
- Escalation badges only for open / in-progress cases.

## Constraints

- The backend never writes to Zoho. Read-only endpoints; the only new writes are AR reply records and the author field.
- Send only through the existing provider routes; no new sending path in the backend.
- Old history: n8n conversations already imported into the backend appear; provider-only messages that were never stored
  (before the backend received webhooks) do not. If the team needs them, an import of the provider logs is a follow-up.
- Checks: lint 0, typecheck, tests, build; core ruff and suite.

## Left to the builder

Exact endpoint shapes and paging, the author backfill rule for existing rows, component split, and wording on screen,
within the above.

## Order of work

1. Promise status fix and active-only badges (small, ships first).
2. Backend timeline and conversations endpoints, author field.
3. AR reply recording and on-file recipient check.
4. Clients page conversation and "Now" line.
5. Messages page by client with the shared side panel.
