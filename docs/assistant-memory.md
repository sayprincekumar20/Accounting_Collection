# AI assistant: saved conversations and memory

Built 22 Dec 2026 (PRs #159 backend, this PR dashboard). Conversations moved from the browser to the backend's
PostgreSQL, per login, with three kinds of memory and user controls.

## Architecture assessment (before)

- Conversations lived in the browser only (`localStorage`, last 30). They didn't follow a user to another device,
  and two logins on one computer shared them.
- The browser sent the whole history (last 16 messages) with every question. The server kept nothing between
  questions.
- Short-term context was the working set, sent back and forth by the browser. Nothing else was remembered.
- There were no summaries, no business memory, no deletion controls (besides the browser's own storage) and no
  search.
- The 24 assistant actions, the confirmation flow and the audit log were sound and are kept as they are.

## What changed

```
browser ──(cookie)──> dashboard server ──(service key + owner from the session)──> core /v1/assistant ──> PostgreSQL
```

- **Owner:** the dashboard server works it out from the session cookie (`src/lib/assistant/owner.ts`). The browser
  never chooses it, and owner headers a browser sends are ignored. Phase 1 owner = the team login: `admin` or `ar`.
  The Sales login can't reach the assistant.
- **Chat** (`/api/assistant/chat` with `conversation_id` + `message`):
  1. The server saves the question.
  2. It reads the conversation's stored messages, summary, short-term context and the business memory.
  3. It folds old messages into a rolling summary when needed.
  4. It answers with the existing tools.
  5. It saves the answer (with tool statuses, confirmation and composer) and the new context.
  - The history the browser sends is only used when the memory backend is down. The user is told the answer was
    not saved.
- **Old answers are history.** The system prompt and the summary both say that amounts and statuses must be read
  again with the tools. When the client or list meant is unclear, the assistant asks.

## Memory types

| Type                 | Where                               | What                                                      | Cleared by                                |
| -------------------- | ----------------------------------- | --------------------------------------------------------- | ----------------------------------------- |
| Short-term (session) | `assistant_context_state`           | client discussed, working set, filters, last tools        | Reset memory, Delete, Clear all           |
| Conversation summary | `assistant_memory` scope `summary`  | findings, decisions, open questions of the older messages | Reset memory, Delete, Clear all           |
| Business memory      | `assistant_memory` scope `business` | company rules, terms, approved workflows                  | the admin login only, one entry at a time |

Customer discussions never become business memory by themselves: only the admin login adds entries.

## Context window

- `ASSISTANT_HISTORY_MAX_MESSAGES` (default 24, range 4 to 200) and `ASSISTANT_HISTORY_TOKEN_BUDGET` (default
  12000, estimated as 4 characters per token).
- The newest messages within both limits go to the model. The newest message always goes, even when it is long.
- Older messages not yet in the summary are folded into it first (one extra model call, 60-second limit).
- If the summary can't be made, the model is told how many earlier messages are not shown. Nothing is dropped
  silently.
- Tool results over 24,000 characters are cut, with a note to the model saying the result is incomplete.

## Tables (migration 0036)

- `assistant_conversations`:
  - id (UUID chosen by the dashboard);
  - `owner_type` (`team` | `employee`), `owner_id`, `team_id`, `department_id`, `employee_id`;
  - `visibility` (`owner` | `team` | `department`, today always `owner`);
  - `created_by`, `title`, `status` (`active` | `archived`), `message_count`, timestamps.
  - Index (`owner_type`, `owner_id`, `status`, `updated_at`).
- `assistant_messages`: `conversation_id` (foreign key, on delete cascade), `seq` (unique per conversation), `role`
  (`user` | `assistant`), `content`, `meta` (tool statuses, confirmation, composer, a contact list's context).
- `assistant_context_state`: one row per conversation (foreign key, cascade).
- `assistant_memory`: `scope` `summary` (one per conversation, cascade) or `business` (no conversation). A check
  constraint enforces which is which.
- `assistant_memory_events`: created, renamed, archived, restored, deleted, history cleared, memory reset, summary
  updated, business memory created / updated / deleted. It holds the actor, the owner and counts, **never message
  text**. It has no foreign key, so the record of a deletion stays.

No embeddings are stored. OpenAI chat completions keep no conversation on OpenAI's side, so there is no provider
state to delete.

## Backend API (core, `/v1/assistant`)

Every call needs the service key (`X-API-Key`) and the owner headers. The dashboard sets these from the session:
`X-Owner-Type`, `X-Owner-Id`, `X-Owner-Team`, `X-Owner-Role` (`admin` | `member`) and `X-Acting-User` (label).

| Method and path                                                           | Does                                                                  |
| ------------------------------------------------------------------------- | --------------------------------------------------------------------- |
| GET `/conversations?status=active\|archived`                              | this owner's conversations, newest first                              |
| PUT `/conversations/{id}` `{title?}`                                      | create with this id, or return it if it's the owner's                 |
| GET `/conversations/{id}`                                                 | conversation with messages, summary, context                          |
| PATCH `/conversations/{id}` `{title?, status?}`                           | rename, archive, restore                                              |
| DELETE `/conversations/{id}`                                              | delete, with its messages, summary, context                           |
| DELETE `/conversations?confirm=true`                                      | delete every conversation of this owner                               |
| POST `/conversations/{id}/messages` `{messages: [{role, content, meta}]}` | append (1 to 50)                                                      |
| PATCH `/conversations/{id}/messages/{seq}` `{confirm_state}`              | record Confirm / Cancel on a confirmation                             |
| PUT `/conversations/{id}/context`                                         | short-term context                                                    |
| PUT `/conversations/{id}/summary` `{content, covers_through_seq}`         | rolling summary (version + 1)                                         |
| POST `/memory/reset` `{conversation_id?}`                                 | forget summaries and context of one or all conversations              |
| GET `/search?q=`                                                          | titles and message text of this owner's conversations, with a snippet |
| GET `/business-memory`                                                    | everyone                                                              |
| POST, PATCH `/{id}`, DELETE `/{id}` on `/business-memory`                 | admin owner only (403 otherwise)                                      |

Another owner's conversation answers **404** to every call, including trying to create it with the same id.

## Dashboard API (`/api/assistant/...`, signed in)

- `conversations` (GET list, or `?q=` search; DELETE `?confirm=true`)
- `conversations/$id` (GET, PUT, PATCH, DELETE)
- `conversations/$id/messages` (POST; creates the conversation if needed)
- `conversations/$id/messages/$seq` (PATCH)
- `memory-reset` (POST)
- `business-memory` (GET, POST) and `business-memory/$id` (PATCH, DELETE)
- `chat` (POST): new fields `conversation_id` and `message: {content, context?}`. New event
  `{type: "memory", saved, user_seq?, assistant_seq?, message?, warning?}`.

## Chat window

- **History** (clock button): search, Conversations / Archived tabs, New chat, rename, archive / restore, delete,
  Clear all history, Memory settings (reset this conversation, reset all, business memory).
- **Confirmations:** every delete, clear and reset asks first.
- **Old browser conversations:** conversations saved in the browser before this change get a "Move to my history"
  or "Remove" banner. Nothing about conversations is written to the browser any more.

## Isolation and security (checked live on a local build with a real PostgreSQL, 22 Dec)

- The admin login can't list, open, rename, delete, add to, reset or chat into an AR conversation (404, or "not
  available for this login").
- An AR cookie with forged `X-Owner-Id: admin` headers still gets AR's history.
- The Sales login gets 403; a request with no login gets 401.
- Search only finds the login's own conversations.
- Deleting removes the conversation, messages, summary and context (database checked: 0 rows left); the event
  keeps only counts.
- Clear all needs `confirm=true`, removes only that login's conversations, and leaves business memory, `audit_log`
  and `dashboard_log`.
- Reset keeps the messages.
- Business memory: AR gets 403 on add, change or delete; admin succeeds.
- **Not checked live:** answers, summaries and follow-ups with the real model (no OpenAI access in the test
  workspace). They are covered by automated tests with a scripted model.

## Deployment

1. Merge the backend PR (#159) and redeploy **core** first. Migration 0036 runs on start (`alembic upgrade head`)
   and only adds tables.
2. Merge the dashboard PR and redeploy the **dashboard**.
3. Optional: set `ASSISTANT_HISTORY_MAX_MESSAGES` / `ASSISTANT_HISTORY_TOKEN_BUDGET` in Dokploy (the defaults are
   fine).
4. In the assistant:
   - ask a question, refresh, and check it's in History;
   - open History on another computer with the same login;
   - as admin, add a business memory entry.

If the dashboard is deployed before core, the assistant still answers. History shows "Conversation history is
unavailable" until core is updated.

## Rollback

- **Dashboard:** redeploy the previous image. Conversations stay in the database. Users then see only what is
  still in their browser.
- **Core:** redeploy the previous image. The tables can stay (nothing else reads them). To remove them:
  `alembic downgrade 0035`. That **deletes all saved conversations and business memory**, so export first if
  needed.

## Phase 2: employee logins (not built)

- New conversations of a signed-in employee use `owner_type = 'employee'`, `owner_id = employee id`,
  `team_id = their team`, `visibility = 'owner'` (private).
- **Existing team conversations stay owned by the team.** They are never reassigned to an employee automatically,
  because nobody can tell from the record which employee wrote which message. Employees of that team can read
  them only if the team history is shown to them explicitly (`visibility = 'team'` reads, to be added).
- A private employee conversation is never visible to anyone else unless the employee shares it. A future
  `visibility = 'department'` with a manager role is the only other path.
- Business memory stays global. Department-specific instructions can be added later as `scope = 'department'`
  entries with a `department_id`.
