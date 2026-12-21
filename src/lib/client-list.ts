import { channelOptions } from "@/lib/contact-channels";

// The Clients list: aging, reminder status in plain words, sorting, totals, channels and search reasons.
// Pure: tested in tests/client-list.test.ts.

export interface ListClient {
  client_id: string;
  client_name: string;
  parent_name: string;
  contact_person: string;
  email: string;
  phone: string;
  collection_amount: number;
  overdue_total?: number;
  current_total?: number;
  credit_terms?: string;
  credit_limit?: number | null;
  ar_owner?: string;
  due_date: string;
  invoice_numbers: string;
  sales_person?: string;
  promise_suppressed_until?: string;
  ar_handoff_until?: string;
  last_text_at?: string;
  last_call_at?: string;
}
export interface QueueLite {
  queue_status: string;
  reason?: string;
}

/**
 * Queue rows by client. The queue groups by payer + mobile number, the Clients list by parent + email, so a queue
 * row is filed under both ids (the backend sends the Clients-list id as old_client_id).
 */
export function queueIndex<T extends { client_id: string; old_client_id?: string }>(
  rows: T[],
): Map<string, T[]> {
  const out = new Map<string, T[]>();
  const add = (id: string, r: T) => out.set(id, [...(out.get(id) ?? []), r]);
  for (const r of rows) {
    add(r.client_id, r);
    if (r.old_client_id && r.old_client_id !== r.client_id) add(r.old_client_id, r);
  }
  return out;
}

/** Today in Manila as YYYY-MM-DD. */
export const manilaToday = () => new Date(Date.now() + 8 * 3600000).toISOString().slice(0, 10);

const dayNum = (d: string) => Date.parse(`${d.slice(0, 10)}T00:00:00Z`) / 86400000;
const pl = (n: number, w: string) => `${n} ${w}${n === 1 ? "" : "s"}`;

export type Bucket = "none" | "current" | "1-30" | "31-90" | "90+";
/** Days overdue (negative = due in the future), said in words, and its aging bucket. */
export function aging(
  due: string,
  today = manilaToday(),
): { days: number; text: string; bucket: Bucket } {
  if (!due || Number.isNaN(dayNum(due))) return { days: 0, text: "No due date", bucket: "none" };
  const days = Math.round(dayNum(today) - dayNum(due));
  if (days < 0) return { days, text: `Due in ${pl(-days, "day")}`, bucket: "current" };
  if (days === 0) return { days, text: "Due today", bucket: "current" };
  return {
    days,
    text: `${pl(days, "day")} overdue`,
    bucket: days <= 30 ? "1-30" : days <= 90 ? "31-90" : "90+",
  };
}

export const BUCKET_TONE: Record<Bucket, string> = {
  none: "bg-muted text-muted-foreground",
  current: "bg-muted text-foreground",
  "1-30": "bg-muted text-foreground",
  "31-90": "bg-warning-soft text-warning-strong",
  "90+": "bg-danger-soft text-danger-strong",
};

export const money = (v: number | null | undefined) =>
  `PHP ${Number(v || 0).toLocaleString("en-PH", { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;

/** "25 Dec 2026". */
export function dayDate(v: string | null | undefined): string {
  if (!v) return "—";
  const d = new Date(`${String(v).slice(0, 10)}T00:00:00Z`);
  if (Number.isNaN(d.getTime())) return String(v);
  return new Intl.DateTimeFormat("en-GB", {
    timeZone: "UTC",
    day: "numeric",
    month: "short",
    year: "numeric",
  }).format(d);
}

export type StatusKey =
  | "escalated"
  | "promise"
  | "failed"
  | "awaiting"
  | "scheduled"
  | "not_reached"
  | "reminded"
  | "paused"
  | "skipped"
  | "none";
export const STATUS_LABEL: Record<StatusKey, string> = {
  escalated: "Escalated to AR",
  promise: "On hold: promised to pay",
  failed: "Failed to send",
  awaiting: "Pending approval",
  scheduled: "Scheduled to send",
  not_reached: "Call not reached",
  reminded: "Reminder sent",
  paused: "On hold",
  skipped: "Not contacted (by rule)",
  none: "Not in this week's queue",
};
/** One plain sentence per status, shown when hovering the status. */
const STATUS_HINT: Record<StatusKey, string> = {
  escalated: "The client raised an issue and AR is handling it. No reminders are sent meanwhile.",
  promise: "The client promised to pay. Reminders are on hold until that date.",
  failed: "A message or call could not be sent. Open the client to try again.",
  awaiting: "Not approved yet for this week. Nothing is sent until Accounting approves.",
  scheduled: "Approved. The reminder goes out on its planned day.",
  not_reached: "The call was not answered or did not connect.",
  reminded: "A reminder was sent this week.",
  paused: "On hold because of a payment promise or an escalation.",
  skipped: "This client is never contacted by the reminder rules (for example internal accounts).",
  none: "No reminder is planned for this client this week. If the client is in Contacts to fix, add a contact there.",
};
export const STATUS_TONE: Record<StatusKey, string> = {
  escalated: "bg-danger-soft text-danger-strong",
  promise: "bg-success/12 text-success",
  failed: "bg-danger-soft text-danger-strong",
  awaiting: "bg-warning-soft text-warning-strong",
  scheduled: "bg-muted text-foreground",
  not_reached: "bg-muted text-foreground",
  reminded: "bg-success/12 text-success",
  paused: "bg-muted text-muted-foreground",
  skipped: "bg-muted text-muted-foreground",
  none: "bg-muted text-muted-foreground",
};
const QUEUE_KEY: Record<string, StatusKey> = {
  FAILED: "failed",
  CALL_START_FAILED: "failed",
  WAITING_APPROVAL: "awaiting",
  PENDING: "scheduled",
  WAITING_SCHEDULE: "scheduled",
  PROCESSING: "scheduled",
  CALLING: "scheduled",
  CALL_STARTED: "scheduled",
  CALL_NOT_REACHED: "not_reached",
  SENT: "reminded",
  DELIVERED: "reminded",
  DRY_RUN_SENT: "reminded",
  CALL_CONNECTED: "reminded",
  SUPPRESSED: "paused",
  SKIPPED: "skipped",
};
// When a client has a text row and a call row, the one AR must act on first wins.
const PRIORITY: StatusKey[] = [
  "failed",
  "awaiting",
  "scheduled",
  "not_reached",
  "reminded",
  "paused",
  "skipped",
];

const activeUntil = (v: string | undefined, today: string) => !!v && v.slice(0, 10) >= today;

/** Where the client stands in this week's reminders, in one plain label. */
export function reminderStatus(
  c: ListClient,
  rows: QueueLite[],
  today = manilaToday(),
): { key: StatusKey; label: string; tone: string; hint: string } {
  const out = (key: StatusKey, hint = STATUS_HINT[key]) => ({
    key,
    label: STATUS_LABEL[key],
    tone: STATUS_TONE[key],
    hint,
  });
  if (activeUntil(c.ar_handoff_until, today)) return out("escalated");
  if (activeUntil(c.promise_suppressed_until, today)) return out("promise");
  const keys = new Set(
    rows.map((r) => QUEUE_KEY[String(r.queue_status).toUpperCase()]).filter(Boolean),
  );
  const key = PRIORITY.find((k) => keys.has(k)) ?? "none";
  // A client that is never contacted: say why, in the engine's own words.
  const why =
    key === "skipped"
      ? rows.find((r) => String(r.queue_status).toUpperCase() === "SKIPPED")?.reason
      : "";
  return out(key, why || STATUS_HINT[key]);
}

/** The reminder-status dropdown: only the statuses some client has, with how many (the picked one always stays). */
export function statusOptions(
  list: ListClient[],
  queue: Map<string, QueueLite[]>,
  today: string,
  selected: string,
): [StatusKey, string, number][] {
  const count = new Map<StatusKey, number>();
  for (const c of list) {
    const k = reminderStatus(c, queue.get(c.client_id) ?? [], today).key;
    count.set(k, (count.get(k) ?? 0) + 1);
  }
  const order: StatusKey[] = ["escalated", "promise", ...PRIORITY, "none"];
  return order
    .filter((k) => count.has(k) || k === selected)
    .map((k) => [k, STATUS_LABEL[k], count.get(k) ?? 0]);
}

export type SortKey = "aging" | "amount" | "overdue" | "client" | "last";
const lastContact = (c: ListClient) =>
  Math.max(Date.parse(c.last_text_at || "") || 0, Date.parse(c.last_call_at || "") || 0);
const owed = (c: ListClient) => Number(c.collection_amount || 0);

export function sortClients<T extends ListClient>(
  list: T[],
  key: SortKey,
  dir: "asc" | "desc",
): T[] {
  const sign = dir === "asc" ? 1 : -1;
  const due = (c: ListClient) => (c.due_date ? dayNum(c.due_date) : Number.POSITIVE_INFINITY);
  const cmp: Record<SortKey, (a: T, b: T) => number> = {
    // most days overdue = earliest due date; ties by amount, biggest first
    aging: (a, b) => sign * (due(b) - due(a)) || owed(b) - owed(a),
    amount: (a, b) => sign * (owed(a) - owed(b)),
    overdue: (a, b) => sign * (Number(a.overdue_total || 0) - Number(b.overdue_total || 0)),
    client: (a, b) =>
      sign * a.client_name.localeCompare(b.client_name, "en", { sensitivity: "base" }),
    last: (a, b) => sign * (lastContact(a) - lastContact(b)),
  };
  return [...list].sort(cmp[key]);
}

/** How many invoices are open. */
export const invoiceCount = (c: Pick<ListClient, "invoice_numbers">): number =>
  c.invoice_numbers.split(/[,\s]+/).filter(Boolean).length;

/** The credit limit and how much of it the balance uses (null when the client has no limit). */
export function creditUsed(
  c: Pick<ListClient, "collection_amount" | "credit_limit">,
): { limit: number; pct: number } | null {
  const limit = Number(c.credit_limit || 0);
  if (!(limit > 0)) return null;
  return { limit, pct: Math.round((Number(c.collection_amount || 0) / limit) * 100) };
}

/** "Terms: Net 30 · Sales: Maria · AR: Ana", leaving out what is empty. */
export function detailLine(
  c: Pick<ListClient, "credit_terms" | "sales_person" | "ar_owner">,
): string {
  return [
    c.credit_terms?.trim() && `Terms: ${c.credit_terms.trim()}`,
    c.sales_person?.trim() && `Sales: ${c.sales_person.trim()}`,
    c.ar_owner?.trim() && `AR: ${c.ar_owner.trim()}`,
  ]
    .filter(Boolean)
    .join(" · ");
}

const reachable = (c: ListClient) => channelOptions(c).some((o) => o.available);

/** Totals for the clients shown. */
export function clientSummary(
  list: ListClient[],
  queue: Map<string, QueueLite[]>,
  today = manilaToday(),
): {
  overdue: number;
  over90: { amount: number; count: number };
  noContact: number;
  awaiting: number;
  overdueClients: number;
  outstanding: number;
} {
  let overdue = 0;
  let outstanding = 0;
  let overdueClients = 0;
  const over90 = { amount: 0, count: 0 };
  let noContact = 0;
  let awaiting = 0;
  for (const c of list) {
    const o = Number(c.overdue_total || 0);
    overdue += o;
    outstanding += Number(c.collection_amount || 0);
    if (o > 0) overdueClients += 1;
    if (aging(c.due_date, today).bucket === "90+") {
      over90.amount += o;
      over90.count += 1;
    }
    if (!reachable(c)) noContact += 1;
    if (reminderStatus(c, queue.get(c.client_id) ?? [], today).key === "awaiting") awaiting += 1;
  }
  return {
    overdue,
    over90,
    noContact,
    awaiting,
    overdueClients,
    outstanding: Math.round(outstanding * 100) / 100,
  };
}

const CHIP: Record<string, string> = {
  email: "Email",
  sms: "SMS",
  viber: "Viber",
  whatsapp: "WhatsApp",
  call: "Call",
};
/** The channels the Contact dialog would offer (one rule everywhere). */
export function channelChips(
  c: Pick<ListClient, "email" | "phone" | "client_id" | "client_name">,
): string[] {
  const ok = new Set(
    channelOptions({ ...c, contact_person: "" } as Parameters<typeof channelOptions>[0])
      .filter((o) => o.available)
      .map((o) => o.channel),
  );
  return ["email", "sms", "viber", "whatsapp", "call"]
    .filter((k) => ok.has(k as never))
    .map((k) => CHIP[k]!);
}

/** Why a row matched the search, when it is not the client's name ("" when the name matched or no search). */
export function matchReason(c: ListClient, q: string): string {
  const s = q.trim().toLowerCase();
  if (!s) return "";
  if (`${c.client_name} ${c.parent_name}`.toLowerCase().includes(s)) return "";
  const inv = c.invoice_numbers.split(/[,\s]+/).find((n) => n.toLowerCase().includes(s));
  if (inv) return `Invoice ${inv}`;
  const fields: [string, string | undefined][] = [
    ["Contact", c.contact_person],
    ["Email", c.email],
    ["Phone", c.phone],
    ["Sales", c.sales_person],
  ];
  const hit = fields.find(([, v]) => (v || "").toLowerCase().includes(s));
  return hit ? `${hit[0]}: ${hit[1]}` : "";
}
