// What to tell AR right after saving approvals: where each client stands in the Queue now. Used by the Approve page
// and the AI assistant. The backend brings the queue up to date first (POST /v1/engine/queue/refresh).

export interface QueueStanding {
  client_id: string;
  /** The queue row's status, or NOT_LISTED when the engine cannot put the client in the queue. */
  status: string;
  reason: string;
  /** YYYY-MM-DD, the client's contact day this week. */
  planned_day: string | null;
  kinds: string[];
}
export interface QueueRefresh {
  built: boolean;
  /** Why the queue was not rebuilt: WEEKEND or ENGINE_OFF. */
  why: string;
  clients: QueueStanding[];
}

const weekday = (d: string) =>
  new Date(`${d}T00:00:00Z`).toLocaleDateString("en-PH", {
    weekday: "long",
    month: "short",
    day: "numeric",
    timeZone: "UTC",
  });

const HANDLED = [
  "SENT",
  "DELIVERED",
  "LOCKED",
  "PROCESSING",
  "CALLING",
  "FAILED",
  "CALL_NOT_REACHED",
  "UNKNOWN",
];

function place(c: QueueStanding): { order: string; text: string; inQueue: boolean } {
  if (c.status === "PENDING")
    return { order: "0", text: "ready to contact in the next sending hours", inQueue: true };
  if (c.status === "WAITING_SCHEDULE")
    return c.planned_day
      ? {
          order: `1${c.planned_day}`,
          text: `planned for ${weekday(c.planned_day)}`,
          inQueue: true,
        }
      : { order: "2", text: "with no sending day left this week", inQueue: true };
  if (c.status === "WAITING_QUOTA")
    return { order: "3", text: "waiting for the daily limit", inQueue: true };
  if (c.status === "SUPPRESSED")
    return { order: "4", text: "paused (open promise or escalation)", inQueue: true };
  if (HANDLED.includes(c.status))
    return { order: "5", text: "already handled this week", inQueue: true };
  if (c.status === "SKIPPED")
    return {
      order: "6",
      text: `not contacted: ${c.reason || "excluded by the rules"}`,
      inQueue: false,
    };
  if (c.status === "WAITING_APPROVAL")
    return { order: "7", text: "with no approved invoice to send", inQueue: false };
  return { order: "8", text: "with a contact problem, see Contacts to fix", inQueue: false };
}

const clients = (n: number) => `${n} ${n === 1 ? "client" : "clients"}`;

export function approvalMessage(
  approve: boolean,
  saved: number,
  queue: QueueRefresh | null,
): string {
  const head = approve ? `Approved ${clients(saved)}.` : `Approval removed for ${clients(saved)}.`;
  if (!queue || queue.why === "ENGINE_OFF")
    return `${head} The Queue could not be updated right now; it updates by itself.`;
  if (queue.why === "WEEKEND")
    return approve
      ? `${head} A weekend approval counts for next week, so the Queue shows it from Monday.`
      : `${head} The Queue updates on Monday.`;
  if (!approve) {
    const kept = queue.clients.filter((c) => HANDLED.includes(c.status)).length;
    return kept
      ? `${head} ${clients(kept)} had already been contacted or was being contacted, and stays in the Queue.`
      : `${head} No longer in the Queue.`;
  }
  const groups = new Map<string, { n: number; text: string; inQueue: boolean }>();
  for (const c of queue.clients) {
    const p = place(c);
    const key = p.order + p.text;
    const g = groups.get(key) ?? { n: 0, text: p.text, inQueue: p.inQueue };
    g.n += 1;
    groups.set(key, g);
  }
  const sorted = [...groups.entries()].sort(([a], [b]) => a.localeCompare(b)).map(([, g]) => g);
  const say = (inQueue: boolean) =>
    sorted
      .filter((g) => g.inQueue === inQueue)
      .map((g) => `${g.n} ${g.text}`)
      .join("; ");
  const inside = say(true);
  const outside = say(false);
  return [
    head,
    inside && `In the Queue now: ${inside}.`,
    outside && `Not in the Queue: ${outside}.`,
  ]
    .filter(Boolean)
    .join(" ");
}
