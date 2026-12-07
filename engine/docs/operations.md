# Operations: reliability, alerts, logs

## Jobs never get lost or run twice
- **Job lock** (Redis `dv:job-lock:<job>`): each step (collect, read, extract) takes the job's
  lock; a second delivery of the same job (Redis redelivery, a recovery re-queue, a double click)
  finds it and does nothing. The lock expires by itself (`JOB_LOCK_TTL_SECONDS`, 15 min) if the
  worker dies and is extended after every file.
- **Status checks**: every step only runs from its own starting status, so a late duplicate
  after the step finished is a no-op.
- **Heartbeat**: `heartbeat_at` is set after every file, so a large account that keeps moving is
  never treated as stuck (no fixed 30-minute limit any more). A planned retry (Zoho or the AI
  service unavailable) also counts as progress until the retry time.
- **Recovery** (scheduler, every minute): an unfinished job with no progress for
  `JOB_RECOVER_AFTER_MINUTES` (10) that no worker holds is queued again at the step where it
  stopped (`JOB_RECOVERED` event). Not while other tasks are still waiting in the queue.
  After `JOB_MAX_RECOVERIES` (3) re-queues, or `JOB_MAX_MINUTES` (240) without progress, it is
  closed as Failed with the reason; batch rows show it, and Retry checks it again.
- **Redeploy / worker restart**: the worker gets 2 minutes to finish running checks; tasks are
  acknowledged only when finished, so cut-off ones are delivered again or recovered.
- **Collect retried**: an interrupted collection starts its file list again (no duplicate rows).

## Alert emails (`ALERT_EMAILS`, comma list; sent with the Gmail account)
| Alert | When | How often |
|---|---|---|
| Batch completed | only with `ALERT_BATCH_COMPLETED=true` (off: results are in the dashboard) | once per batch |
| Batch failing | ≥ `ALERT_FAILURE_RATE` (30%) of ≥ `ALERT_FAILURE_MIN_CHECKS` (5) finished checks failed | once per batch |
| Many failures | ≥ `ALERT_FAILED_JOBS_PER_HOUR` (5) checks failed in the last hour (any source) | once per hour |
| Worker down / back | the worker does not answer pings for `ALERT_SERVICE_DOWN_MINUTES` (10) | once per outage |
| Scheduler down / back | the scheduler's heartbeat is older than 10 minutes (watched by the API) | once per outage |

Without `ALERT_EMAILS` the alerts are only written to the logs (WARNING, event `ALERT`).

## Execution logs (dashboard: Document Verification → Logs)
Engine log lines (INFO and above, every job event) are stored in `execution_logs` with level,
component (api / worker / scheduler), event, job, account and batch, secrets and TINs masked.
Filter by level, component, event, job, account, batch, text and time; older than
`LOG_RETENTION_DAYS` (90) are deleted daily. The tab also shows scheduler / worker status,
queue length, running and stuck checks, and 24-hour counts.

## WorkDrive throttling (F7008)
All WorkDrive calls share one rate limit across processes (`WORKDRIVE_RATE_PER_MINUTE`, 60) and
uploads share a concurrency cap (`WORKDRIVE_MAX_UPLOADS`, 2). A throttled call (F7008 in any
HTTP status, or 429) and server errors are retried with exponential backoff and jitter
(2, 4, 8 … s, max 120 s, `WORKDRIVE_MAX_RETRIES` 6; `Retry-After` respected). Calls, retries,
throttles and waiting time are recorded on the `WORKDRIVE_SYNCED` / `WORKDRIVE_FAILED` event.
