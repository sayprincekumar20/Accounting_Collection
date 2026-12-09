# Staging copy of the new backend (Dokploy)

Purpose: try the backend on **real traffic in shadow mode** (n8n still does the work; the backend only records what it
would have done), with **no way to reach a client**. Two services, both from the branch `core-backend`.

## Why it is safe
- `OUTBOUND_ENABLED` is written as `"false"` in `docker-compose.dokploy.yml`; Dokploy's Environment tab cannot override it.
- The backend has **no public address** (no Traefik labels, no published ports): it is reachable only from the dashboard
  inside the Docker network, as `http://rgf-core-api:8000`. PostgreSQL is internal too.
- The staging dashboard is deployed **without** any key that can send: no `N8N_CONTACT_SECRET`, `N8N_WA_REMINDER_KEY`,
  Gmail, Telerivet, Twilio or Vapi keys. Buttons that contact clients simply fail.
- The one thing staging can change is **data in n8n** (an approval, an escalation status, a log line), exactly as the live
  dashboard can. Use only the test account (`ZOHO FORM TEST ACCOUNT`): approving a real client on staging approves it for
  the live automation.

## 1. Backend: Dokploy > project > Create Service > Compose
| Setting | Value |
| --- | --- |
| Name | `rgf-core-staging` |
| Source | GitHub, `sayprincekumar20/Accounting_Collection`, branch `core-backend` |
| Compose Type | Docker Compose |
| Compose Path | `./core/docker-compose.dokploy.yml` |

Environment:
```
CORE_POSTGRES_PASSWORD=<long random text>
SERVICE_API_KEY=<random text, 32+ characters: the dashboard sends it as X-API-Key>
N8N_API_KEY=<the same n8n read key the dashboard uses>
APP_ENV=staging
```
Do not add `N8N_CONTACT_SECRET` or any provider key. Deploy. The `migrate` container finishes, then `api` is healthy.

## 2. Check it (terminal of the `api` container)
```
python -m app.tools.preflight
```
Expect PASS for the outbound lock, service key, API docs, database, switches (13 on n8n) and n8n read access; SKIP for
write access and the statement PDF key.

## 3. Staging dashboard: Create Service > Application
Same repository and branch `core-backend`, build type Dockerfile (root `Dockerfile`), port 3000, a generated or staging
domain. Environment: copy ONLY these from production: `N8N_API_KEY`, `N8N_APPROVAL_SECRET`, `N8N_WORKLIST_SECRET`,
`OPENAI_API_KEY` (optional). New values: `DASHBOARD_USER`, `DASHBOARD_PASSWORD` (different password),
`DASHBOARD_SESSION_SECRET`. Add `CORE_URL=http://rgf-core-api:8000` and `CORE_API_KEY=<SERVICE_API_KEY>`.

## 4. Shadow mode (terminal of the `api` container)
```
python -m app.tools.switch set wave1.approvals shadow --by "Your Name"
python -m app.tools.switch set wave1.escalations shadow --by "Your Name"
python -m app.tools.switch set wave1.logs shadow --by "Your Name"
python -m app.tools.switch list
```
`wave1.reminders` and `wave1.contact_commands` stay on `n8n`.

## 5. Try it on the test account, then read the result
Approve the test account with one invoice unticked, remove the approval, change the status of a test escalation, ask the
assistant to diagnose an issue. Then:
```
python -m app.tools.shadow_report --hours 2
```
Each click should appear as one dry run (approvals, escalation status changes, history lines).

## Before a piece moves to `core` (later, with the owner's permission)
The backend then writes to n8n's tables, so the n8n key needs write access. Test it without changing anything:
```
python -m app.tools.preflight --check-write "ZOHO FORM TEST ACCOUNT___pk8543264@gmail.com-1792978261646"
```
Moving a piece needs `python -m app.tools.switch set <key> core --by "Your Name" --confirm-live`, and the n8n workflow
`35_Batch_Regenerate_Statement_PDFs` must be published first (approvals only).

## Undo
Delete both services in Dokploy. Nothing in the live system was changed by having them.
