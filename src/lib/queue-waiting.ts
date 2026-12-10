/** The Reminder Queue shows only clients Accounting has approved on the Approve page, for this week.
 *  Entries still waiting for approval live on Approve. Every status the engine gives an approved row is here,
 *  including paused rows (open promise or AR escalation) and finished ones (delivered, call answered). Skipped
 *  entries stay reachable through the status filter. */
export const QUEUE_STATUSES_SHOWN = [
  "WAITING_SCHEDULE",
  "PENDING",
  "WAITING_QUOTA",
  "CALLING",
  "SENT",
  "DELIVERED",
  "LOCKED",
  "FAILED",
  "CALL_NOT_REACHED",
  "SUPPRESSED",
] as const;

/** The status filter on the Queue page: one choice per thing the engine can do with a row. */
export const QUEUE_FILTERS = [
  { value: "all", label: "Approved this week (default)" },
  { value: "q_WAITING_SCHEDULE", label: "Waiting for planned day" },
  { value: "q_PENDING", label: "Ready to send" },
  { value: "q_WAITING_QUOTA", label: "Waiting on daily limit" },
  { value: "q_SENT", label: "Sent or call answered" },
  { value: "q_FAILED", label: "Failed" },
  { value: "q_NOT_REACHED", label: "Call not reached" },
  { value: "q_SUPPRESSED", label: "Paused (promise or escalation)" },
  { value: "q_SKIPPED", label: "Not contacted (5+ branches, owner, internal)" },
  { value: "q_EARLIER", label: "Earlier weeks" },
] as const;

const FILTER_STATUSES: Record<string, readonly string[]> = {
  q_WAITING_SCHEDULE: ["WAITING_SCHEDULE"],
  q_PENDING: ["PENDING"],
  q_WAITING_QUOTA: ["WAITING_QUOTA"],
  q_SENT: ["SENT", "DELIVERED", "LOCKED", "CALLING"],
  q_FAILED: ["FAILED"],
  q_NOT_REACHED: ["CALL_NOT_REACHED"],
  q_SUPPRESSED: ["SUPPRESSED"],
  q_SKIPPED: ["SKIPPED"],
};

/** Does a row with this status belong under this filter choice (q_EARLIER and q_NOTYET are decided by the page). */
export function matchesQueueFilter(filter: string, status: string | null | undefined): boolean {
  const st = String(status ?? "").toUpperCase();
  if (filter === "all") return isInQueue(st);
  return (FILTER_STATUSES[filter] ?? []).includes(st);
}

export function isInQueue(status: string | null | undefined): boolean {
  return (QUEUE_STATUSES_SHOWN as readonly string[]).includes(String(status ?? "").toUpperCase());
}

export type AgentProgress = "not_yet" | "tried" | "sent" | "failed";

export interface AgentState {
  progress: AgentProgress;
  label: string;
  note: string;
}

/** Has the agent tried to reach the client through the channel yet, and if not, why not. */
export function agentState(row: {
  queue_status: string;
  attempted_date?: string | null;
  sent_date?: string | null;
  collection_schedule?: string | null;
  preferred_channel?: string | null;
}): AgentState {
  const st = String(row.queue_status ?? "").toUpperCase();
  const channel = String(row.preferred_channel ?? "").trim();
  const via = channel ? `via ${channel}` : "";
  if (st === "LOCKED")
    return { progress: "sent", label: "Call answered", note: "done for this week" };
  if (st === "DELIVERED") return { progress: "sent", label: "Delivered", note: via };
  if (row.sent_date || st === "SENT") {
    return { progress: "sent", label: "Sent", note: via };
  }
  if (st === "FAILED") {
    return { progress: "failed", label: "Tried, failed", note: "needs a retry" };
  }
  if (st === "CALL_NOT_REACHED") {
    return { progress: "failed", label: "Not reached", note: "call again later" };
  }
  if (st === "CALLING") return { progress: "tried", label: "Calling", note: "call in progress" };
  if (st === "SUPPRESSED") {
    return { progress: "not_yet", label: "Paused", note: "open promise or AR escalation" };
  }
  if (row.attempted_date) {
    return { progress: "tried", label: "Tried", note: channel ? `via ${channel}` : "" };
  }
  const when = String(row.collection_schedule ?? "").trim();
  if (st === "WAITING_SCHEDULE") {
    return {
      progress: "not_yet",
      label: "Not yet",
      note: "waits for its planned day",
    };
  }
  if (st === "WAITING_QUOTA") {
    return { progress: "not_yet", label: "Not yet", note: "waits for message quota" };
  }
  return {
    progress: "not_yet",
    label: "Not yet",
    note: when ? `preferred day: ${when}` : "ready to go",
  };
}

/** Total owed by the clients in these queue rows: a client with a text row and a call row counts once. */
export function amountOnce(
  rows: { client_id?: string | null; collection_amount?: unknown }[],
): number {
  const seen = new Map<string, number>();
  rows.forEach((r, i) => {
    const key = r.client_id || `row-${i}`;
    const amount = Number(r.collection_amount);
    if (Number.isFinite(amount) && !seen.has(key)) seen.set(key, amount);
  });
  let total = 0;
  for (const v of seen.values()) total += v;
  return Math.round(total * 100) / 100;
}

export interface ClientEntry<T> {
  key: string;
  text?: T;
  call?: T;
  rows: T[];
  sentDate: string;
}

/** One Queue Entries line per client: the engine keeps a text row and a call row, the page shows them together.
 *  A row without a kind (n8n) is a text row. A second row of the same kind starts a new line, so nothing is lost. */
export function byClient<
  T extends {
    queue_id: string;
    client_id: string;
    kind?: string | null;
    sent_date?: string | null;
  },
>(rows: T[]): ClientEntry<T>[] {
  const out: ClientEntry<T>[] = [];
  const open = new Map<string, ClientEntry<T>>();
  for (const r of rows) {
    const slot = String(r.kind ?? "").toUpperCase() === "CALL" ? "call" : "text";
    let entry = open.get(r.client_id);
    if (!entry || entry[slot]) {
      entry = { key: r.client_id, rows: [], sentDate: "" };
      open.set(r.client_id, entry);
      out.push(entry);
    }
    entry[slot] = r;
    entry.rows.push(r);
    if (r.sent_date && r.sent_date > entry.sentDate) entry.sentDate = r.sent_date;
  }
  return out;
}
