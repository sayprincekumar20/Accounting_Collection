/** The Reminder Queue shows only clients Accounting has approved on the Approve page, for this weekly cycle.
 *  Entries still waiting for approval are not shown here (they live on Approve). Skipped, held, suppressed and
 *  paid entries stay reachable through the status filter. */
export const QUEUE_STATUSES_SHOWN = [
  "WAITING_SCHEDULE",
  "PENDING",
  "WAITING_QUOTA",
  "FAILED",
  "SENT",
] as const;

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
  if (row.sent_date || st === "SENT") {
    return { progress: "sent", label: "Sent", note: channel ? `via ${channel}` : "" };
  }
  if (st === "FAILED") {
    return { progress: "failed", label: "Tried, failed", note: "needs a retry" };
  }
  if (row.attempted_date) {
    return { progress: "tried", label: "Tried", note: channel ? `via ${channel}` : "" };
  }
  const when = String(row.collection_schedule ?? "").trim();
  if (st === "WAITING_SCHEDULE") {
    return {
      progress: "not_yet",
      label: "Not yet",
      note: when ? `waits for ${when}` : "waits for its collection day",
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
