// Overview cards: what is really waiting in the queue, and promises made on a specific call. Pure, unit-tested.
type Row = Record<string, unknown>;
const s = (v: unknown) => (v == null ? "" : String(v));

/** Queue rows split by meaning: still to be sent, already sent, skipped by a rule (stale rows are ignored). */
export function queueBreakdown(rows: Row[]) {
  const out = { waiting: 0, waitingAmount: 0, sent: 0, skipped: 0 };
  for (const r of rows) {
    const st = s(r["queue_status"]).toUpperCase();
    if (!st || st === "STALE") continue;
    if (st === "SENT") out.sent++;
    else if (st.startsWith("SKIPPED")) out.skipped++;
    else {
      out.waiting++;
      out.waitingAmount += Number(r["collection_amount"] || 0);
    }
  }
  return out;
}

/**
 * The promise to pay made ON this call: recorded for the same client on the voice channel between the start of
 * the call and 15 minutes after it ended (the promise is saved during the call or by the end-of-call report).
 */
export function promiseForCall<
  T extends { client_id: string; channel: string; recorded_at: string },
>(
  promises: T[],
  call: { client_id: string; startedAt: string; endedAt?: string | null },
): T | undefined {
  const start = new Date(call.startedAt).getTime();
  if (!start || !call.client_id) return undefined;
  const end = new Date(call.endedAt || call.startedAt).getTime() || start;
  return promises.find((p) => {
    if (p.client_id !== call.client_id || s(p.channel).toLowerCase() !== "voice") return false;
    const t = new Date(p.recorded_at).getTime();
    return !!t && t >= start - 60000 && t <= end + 15 * 60000;
  });
}

const WAITING = new Set(["PENDING", "WAITING_SCHEDULE", "WAITING_QUOTA", "CALLING"]);
const DONE = new Set(["SENT", "DELIVERED", "LOCKED"]);
const ATTENTION = new Set(["FAILED", "CALL_NOT_REACHED"]);

/** This week's queue by CLIENT (the engine keeps a text row and a call row per client). Approved clients only:
 *  contacted = its text or call went out; paused = open promise or escalation; needs attention = failed or not
 *  reached; waiting = the rest of the approved clients (planned day ahead, ready, daily limit). */
export function weekQueue(rows: Row[]) {
  const by = new Map<string, { statuses: string[]; amount: number }>();
  for (const r of rows) {
    const st = s(r["queue_status"]).toUpperCase();
    if (!WAITING.has(st) && !DONE.has(st) && !ATTENTION.has(st) && st !== "SUPPRESSED") continue;
    const id = s(r["client_id"]);
    const e = by.get(id) ?? { statuses: [], amount: Number(r["collection_amount"] || 0) };
    e.statuses.push(st);
    by.set(id, e);
  }
  const out = {
    approved: by.size,
    waiting: 0,
    waitingAmount: 0,
    contacted: 0,
    paused: 0,
    needsAttention: 0,
  };
  for (const e of by.values()) {
    if (e.statuses.some((x) => DONE.has(x))) out.contacted++;
    else if (e.statuses.every((x) => x === "SUPPRESSED")) out.paused++;
    else if (e.statuses.some((x) => ATTENTION.has(x))) out.needsAttention++;
    else {
      out.waiting++;
      out.waitingAmount += e.amount;
    }
  }
  out.waitingAmount = Math.round(out.waitingAmount * 100) / 100;
  return out;
}

interface WeekSummary {
  approvals: { clients: number; amount: number };
  texts: { sent: number };
  calls: { placed: number; picked_up: number };
  replies: { total: number };
  promises: number;
  collected: { amount: number };
  /** Manual contacts from Clients -> Contact, counted apart from the automation (absent in older weeks). */
  manual?: { texts: number; calls: number };
}
const shortDay = (ymd: string) =>
  new Date(ymd + "T00:00:00Z").toLocaleDateString("en-US", {
    month: "short",
    day: "numeric",
    timeZone: "UTC",
  });

/** The Overview's "this week" figures (Monday to Sunday, Manila) with last week beside them, from the backend's
 *  weekly report: only invoices Accounting approved count. */
export function weekFigures(
  r: {
    week_start: string;
    week_end: string;
    summary: WeekSummary;
    previous?: WeekSummary;
    clients?: { replies?: number; test_account?: boolean }[];
  } | null,
) {
  if (!r) return null;
  const pair = (f: (x: WeekSummary) => number) => ({
    now: f(r.summary),
    before: r.previous ? f(r.previous) : null,
  });
  return {
    week: `${shortDay(r.week_start)} – ${shortDay(r.week_end)}`,
    approved: pair((x) => x.approvals.clients),
    approvedAmount: r.summary.approvals.amount,
    collected: pair((x) => x.collected.amount),
    texts: pair((x) => x.texts.sent),
    calls: pair((x) => x.calls.placed),
    callsAnswered: pair((x) => x.calls.picked_up),
    promises: pair((x) => x.promises),
    replies: pair((x) => x.replies.total),
    /** How many clients wrote those messages (the test account left out). */
    replyClients: (r.clients ?? []).filter((c) => !c.test_account && (c.replies ?? 0) > 0).length,
    manual: pair((x) => (x.manual?.texts ?? 0) + (x.manual?.calls ?? 0)),
  };
}
