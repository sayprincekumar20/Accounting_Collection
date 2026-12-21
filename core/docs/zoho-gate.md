# Shared Zoho rate limiter (`zoho_gate`)

rgf-core (collections) and rgf-purchases call the same Zoho organisation (826683343). Zoho counts their calls together
(about 100 a minute, and a daily limit by plan: Standard 2,000, Professional 5,000, Premium and above 10,000). Each
service used to keep its own count in memory, which could not see the other service and was reset by a restart.

Both services now take a slot in one small shared PostgreSQL database, `zoho_gate`, before every Zoho call
(`app/zoho_gate.py`). rgf-purchases keeps its own copy of that file, implementing the same contract below; neither
service imports the other's code or reads the other's database.

## Contract

Two tables (created automatically on first use, or by hand with the SQL in `SCHEMA` in `app/zoho_gate.py`):

- `zoho_budget (scope, window_kind, window_start, used)`: the counters. `scope` is `org:<org id>` for the whole
  organisation or `svc:<org id>:<service>` for one service. `window_kind` is `minute` (the current minute, database
  clock) or `day` (the Manila calendar day).
- `zoho_limits (scope, window_kind, max_calls, note)`: the organisation's limits, set once by the owner. Without a
  `minute` row the organisation minute limit is 90; without a `day` row the day is counted but not capped.

One slot = one transaction that adds 1 to four counters in this fixed order: service minute, organisation minute,
service day, organisation day. Each is an `insert … on conflict do update set used = used + 1 where used < limit`.
If any counter is full nothing is counted (rollback):

- a full minute: the caller waits for the next minute and tries again;
- a full day: the call is refused (`ZohoBudgetExhausted`, which callers see as an ordinary `ZohoError`).

Priority: `routine` calls (scheduled pulls, imports) are refused once the organisation has used 85% of its daily
limit; `essential` calls (webhook work, manual syncs, live reads) continue until the limit. Every rgf-core call is
`essential`.

If the gate database cannot be reached, a service falls back to its in-process gate and logs it once: a gate problem
never stops collections.

## Settings (Dokploy > Environment)

| Variable | rgf-core | rgf-purchases |
| --- | --- | --- |
| `ZOHO_GATE_URL` | `postgresql+psycopg://zoho_gate:<password>@<host>:5432/zoho_gate` | same database |
| `ZOHO_GATE_SERVICE` | `core` | `purchases` |
| `ZOHO_GATE_MINUTE_LIMIT` | `60` | `30` |
| `ZOHO_GATE_DAY_LIMIT` | `0` (counted, no cap) | `800` |

Empty `ZOHO_GATE_URL` = the old in-process gate (`ZOHO_CALLS_PER_MINUTE`), exactly as before. That is the switch:
setting it turns the shared gate on, clearing it turns it off.

## Setting it up

1. On the Postgres server, create the database and a user that can use only it:
   ```sql
   create database zoho_gate;
   create user zoho_gate with password '<long random>';
   grant all privileges on database zoho_gate to zoho_gate;
   \c zoho_gate
   grant all on schema public to zoho_gate;
   ```
2. Set `ZOHO_GATE_URL` (and the other three) on rgf-core and redeploy. The tables are created on the first Zoho call.
3. Once the Zoho Books plan is confirmed, set the organisation's limits (example for Standard, 2,000 a day, with 10%
   kept back for people using Zoho integrations by hand):
   ```sql
   insert into zoho_limits (scope, window_kind, max_calls, note) values
     ('org:826683343', 'minute', 90,   'Zoho allows 100'),
     ('org:826683343', 'day',    1800, 'Standard plan 2000 minus 10%')
   on conflict (scope, window_kind) do update set max_calls = excluded.max_calls, note = excluded.note, updated_at = now();
   ```
4. Check: `GET /v1/zoho/gate` on rgf-core shows today's calls per service and for the organisation.

Note: the organisation counter includes Zoho CRM calls made by rgf-core. CRM has its own (credit-based) limits, so
the shared count is on the safe side.
