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
  /** Day the engine planned the text / call (YYYY-MM-DD). */
  planned_day?: string;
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

/**
 * Where a client stands in this week's reminders, in four statuses (Prince, 22 Dec 2026). The engine builds the
 * week's list on Monday 00:00 (Manila); a client is either approved and on its way, waiting for approval, missing
 * contact details in Zoho (the engine could not build a reminder), or not contacted by a rule.
 */
export type StatusKey = "approved" | "awaiting" | "missing" | "skipped";
export const STATUS_LABEL: Record<StatusKey, string> = {
  approved: "Approved for this week",
  awaiting: "Pending approval",
  missing: "Missing contact details",
  skipped: "Not contacted (by rule)",
};
const STATUS_HINT: Record<StatusKey, string> = {
  approved: "Approved by Accounting: texted and called on its planned day this week.",
  awaiting: "In this week's list but not approved yet. Nothing is sent until Accounting approves.",
  missing:
    "No phone and no email in Zoho. Fix it on Contacts to fix; it is checked again next Monday.",
  skipped: "Not in this week's reminder list (made Monday 00:00). It is checked again next Monday.",
};
export const STATUS_TONE: Record<StatusKey, string> = {
  approved: "bg-success/12 text-success",
  awaiting: "bg-warning-soft text-warning-strong",
  missing: "bg-danger-soft text-danger-strong",
  skipped: "bg-muted text-muted-foreground",
};

/** A problem the reminder engine found in Zoho for a paying account (from /v1/engine/contacts-to-fix). */
export interface EngineFix {
  code: string;
  label: string;
  how_to_fix: string;
  /** The accounts involved, for a parent problem: "A > B". */
  chain: string;
  payer_name: string;
  /** The invoice numbers it affects, comma separated. */
  detail: string;
}

/** Engine problems by invoice number, so a Clients-list row finds its own. */
export function fixByInvoice(items: EngineFix[]): Map<string, EngineFix> {
  const out = new Map<string, EngineFix>();
  for (const f of items)
    for (const n of String(f.detail ?? "").split(/,\s*/))
      if (n.trim() && !out.has(n.trim())) out.set(n.trim(), f);
  return out;
}
export function fixFor(
  c: Pick<ListClient, "invoice_numbers">,
  byInvoice: Map<string, EngineFix>,
): EngineFix | undefined {
  for (const n of String(c.invoice_numbers ?? "").split(/\s*,\s*/))
    if (byInvoice.has(n)) return byInvoice.get(n);
  return undefined;
}

// An approved client's progress, the one AR must act on first.
const PROGRESS: [string[], string][] = [
  [["FAILED", "CALL_START_FAILED"], "Failed to send"],
  [["CALL_NOT_REACHED"], "Call not reached"],
  [["WAITING_QUOTA"], "Waiting: daily limit reached"],
  [["PENDING", "WAITING_SCHEDULE", "PROCESSING", "CALLING", "CALL_STARTED"], "Scheduled"],
  [["SENT", "DELIVERED", "DRY_RUN_SENT", "CALL_CONNECTED", "LOCKED"], "Reminder sent"],
];
const APPROVED = new Set(PROGRESS.flatMap(([s]) => s));

/** Where the client stands in this week's reminders: one of four statuses, why, and (approved) how far it got. */
export function reminderStatus(
  c: ListClient,
  rows: QueueLite[],
  _today = manilaToday(),
  fix?: EngineFix,
): { key: StatusKey; label: string; tone: string; hint: string; detail: string } {
  const out = (key: StatusKey, hint = STATUS_HINT[key], detail = "") => ({
    key,
    label: STATUS_LABEL[key],
    tone: STATUS_TONE[key],
    hint,
    detail,
  });
  const st = (r: QueueLite) => String(r.queue_status).toUpperCase();
  const approved = rows.filter((r) => APPROVED.has(st(r)));
  if (approved.length) {
    for (const [codes, text] of PROGRESS) {
      const r = approved.find((x) => codes.includes(st(x)));
      if (!r) continue;
      const day = text === "Scheduled" && r.planned_day ? dayDate(r.planned_day) : "";
      return out("approved", STATUS_HINT.approved, day ? `Scheduled: ${day}` : text);
    }
  }
  if (rows.some((r) => st(r) === "WAITING_APPROVAL")) return out("awaiting");
  const blocked = rows.find((r) => ["SKIPPED", "SUPPRESSED", "STALE"].includes(st(r)));
  if (blocked) {
    const why = String(blocked.reason ?? "").trim();
    if (st(blocked) === "SUPPRESSED")
      return out("skipped", `Paused: ${why || "a payment promise or an AR escalation"}`);
    if (st(blocked) === "STALE")
      return out("skipped", "Paid or changed since Monday's list: no reminder this week.");
    return out("skipped", why || "Never contacted by the reminder rules.");
  }
  // Not in this week's list: say why.
  if (fix)
    return out(
      "missing",
      `${fix.label}${fix.chain ? ` (${fix.chain})` : ""}. ${fix.how_to_fix}`.trim(),
    );
  if (!String(c.phone ?? "").trim() && !String(c.email ?? "").trim()) return out("missing");
  if (!(Number(c.overdue_total || 0) > 0))
    return out("skipped", "Nothing overdue: only invoices not yet due, so no reminder this week.");
  return out("skipped");
}

/** The reminder-status dropdown: the four statuses some client has, with how many (the picked one always stays). */
export function statusOptions(
  list: ListClient[],
  queue: Map<string, QueueLite[]>,
  today: string,
  selected: string,
  fixOf: (c: ListClient) => EngineFix | undefined = () => undefined,
): [StatusKey, string, number][] {
  const count = new Map<StatusKey, number>();
  for (const c of list) {
    const k = reminderStatus(c, queue.get(c.client_id) ?? [], today, fixOf(c)).key;
    count.set(k, (count.get(k) ?? 0) + 1);
  }
  const order: StatusKey[] = ["approved", "awaiting", "missing", "skipped"];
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
  c.invoice_numbers.split(/\s*,\s*/).filter(Boolean).length;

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
