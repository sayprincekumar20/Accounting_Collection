# Database changes register

Every new table or column needs the owner's approval before its migration (or schema) is written. Each entry says
what it holds, why, who reads and writes it, and when it was approved. Tables that existed before this register
started (rgf-core migrations 0001-0034) are described in `app/models.py`.

## `zoho_gate` (shared database, used by rgf-core and rgf-purchases)

Approved: Prince, 18 Dec 2026 (Purchases design v4, point 1: shared PostgreSQL rate limiter, no Redis).
Contract and setup: `docs/zoho-gate.md`.

| Table | Holds | Written by | Read by | Size |
| --- | --- | --- | --- | --- |
| `zoho_budget` | Zoho calls counted per minute and per Manila day, for the organisation and for each service | both services, one row update per Zoho call | both services, `GET /v1/zoho/gate` | a few thousand rows; minute rows deleted after 2 days, day rows after 120 days |
| `zoho_limits` | the organisation's minute and day limits | the owner, by hand (SQL) | both services | 2 rows |

## `purchases_db` (rgf-purchases)

Planned in the Purchases design v4, section 6. Each table is listed here with its columns before its migration is
written.
