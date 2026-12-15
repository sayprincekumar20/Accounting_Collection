// One client's conversation as the backend builds it (GET /v1/clients/{id}/timeline), and how each entry is labelled.

export type EventKind =
  | "reminder"
  | "client"
  | "ai"
  | "ai_draft"
  | "ar"
  | "call"
  | "escalation"
  | "promise"
  | "alert"
  | "followup";
export type ConvChannel = "email" | "sms" | "viber" | "whatsapp" | "voice";

export interface ConvEvent {
  at: string;
  kind: EventKind;
  channel: string;
  author: string;
  text: string;
  status: string;
  ref: string;
  detail: Record<string, unknown>;
}
export interface ConvNow {
  active_promise: { date: string; channel: string } | null;
  holds: number;
  open_escalations: number;
  drafts_waiting: number;
  waiting_since: string | null;
  last_failed_send: string | null;
  /** Grace's call and its retry went unanswered: AR may call by hand. Not an escalation. */
  call_followup?: {
    queue_id: number;
    since: string;
    contact_number: string;
    attempts: { at: string; outcome: string; why: string }[];
  } | null;
}
export interface Conversation {
  client_id: string;
  events: ConvEvent[];
  now: ConvNow;
}

const KIND_LABEL: Record<EventKind, string> = {
  reminder: "Reminder",
  client: "Client",
  ai: "AI answer",
  ai_draft: "AI draft",
  ar: "AR",
  call: "Grace",
  escalation: "Escalation",
  promise: "Promise",
  alert: "Not reached",
  followup: "Call follow-up",
};

/** Who wrote it, e.g. "AR · Joanna". A call the client made is still under Grace (she took it). */
export function eventLabel(e: ConvEvent): string {
  const base = KIND_LABEL[e.kind] ?? e.kind;
  const by = String(e.detail["sent_by"] ?? "");
  return e.kind === "ar" && by ? `${base} · ${by}` : base;
}

const STATUS_LABEL: Record<string, string> = {
  sent: "Sent",
  delivered: "Delivered",
  failed: "Failed",
  received: "",
  waiting: "Waiting for review",
  dismissed: "Dismissed",
  held: "Held back",
  open: "Open",
  in_progress: "In progress",
  resolved: "Resolved",
  kept: "Kept",
  broken: "Broken",
  cancelled: "Cancelled",
  hold: "On hold",
  calling: "Calling",
  answered: "Answered",
  not_reached: "Not reached",
};
export const statusLabel = (s: string) => STATUS_LABEL[s] ?? s;

/** A message's text and the files sent with it ("[Attached: a.pdf, b.png]" at its end). */
export function splitFiles(text: string): { text: string; files: string[] } {
  const m = /\n*\[Attached: ([^\]]*)\]\s*$/.exec(text);
  if (!m) return { text: text.trim(), files: [] };
  const files = m[1]!
    .split(",")
    .map((f) => f.trim())
    .filter(Boolean);
  return { text: text.slice(0, m.index).trim(), files };
}

const DAY = new Intl.DateTimeFormat("en-PH", {
  timeZone: "Asia/Manila",
  weekday: "short",
  month: "short",
  day: "numeric",
  year: "numeric",
});
const TIME = new Intl.DateTimeFormat("en-PH", {
  timeZone: "Asia/Manila",
  hour: "numeric",
  minute: "2-digit",
});
export const timeOf = (iso: string) => TIME.format(new Date(iso));

/** Events grouped by Manila day, oldest first. */
export function groupByDay(events: ConvEvent[]): { day: string; events: ConvEvent[] }[] {
  const out: { day: string; events: ConvEvent[] }[] = [];
  for (const e of events) {
    const day = DAY.format(new Date(e.at));
    if (out.at(-1)?.day !== day) out.push({ day, events: [] });
    out.at(-1)!.events.push(e);
  }
  return out;
}

/** The channel a reply goes out on: the one shown, else the last one the client was reached on (not a call). */
export function replyChannel(
  events: ConvEvent[],
  shown: string,
): "email" | "sms" | "viber" | "whatsapp" {
  const ok = (c: string): c is "email" | "sms" | "viber" | "whatsapp" =>
    c === "email" || c === "sms" || c === "viber" || c === "whatsapp";
  if (ok(shown)) return shown;
  const last = [...events].reverse().find((e) => ok(e.channel));
  return last && ok(last.channel) ? last.channel : "sms";
}
