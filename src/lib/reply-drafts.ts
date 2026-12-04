// Draft replies written by the backend reply agent (core/). Pure helpers, unit-tested in tests/reply-drafts.test.ts.
export type DraftStatus = "draft" | "approved" | "rejected" | "sent" | "suppressed";

export interface ReplyDraft {
  id: number;
  client_id: string;
  channel: string;
  reply_text: string;
  inbound_text: string;
  status: DraftStatus;
  summary: string;
  notified_ar: boolean;
  promise_recorded: boolean;
  guard_notes: string[];
  tool_log: { name: string; ok: boolean }[];
  created_at: string;
  reviewed_by: string;
}

export type DraftView = "review" | "held" | "decided";

export const DRAFT_VIEWS: { id: DraftView; label: string; hint: string }[] = [
  { id: "review", label: "Needs review", hint: "Drafts waiting for Accounting" },
  { id: "held", label: "Held back", hint: "Not to be sent: a person already handles this client" },
  { id: "decided", label: "Decided", hint: "Approved or rejected by Accounting" },
];

export function inView(d: ReplyDraft, view: DraftView): boolean {
  if (view === "review") return d.status === "draft";
  if (view === "held") return d.status === "suppressed";
  return d.status === "approved" || d.status === "rejected" || d.status === "sent";
}

export function countByView(rows: ReplyDraft[]): Record<DraftView, number> {
  return {
    review: rows.filter((d) => inView(d, "review")).length,
    held: rows.filter((d) => inView(d, "held")).length,
    decided: rows.filter((d) => inView(d, "decided")).length,
  };
}

/** The company name part of a client id ("ACME___a@x.ph" -> "ACME"). */
export function companyOf(clientId: string): string {
  return clientId.split("___")[0] || clientId;
}

/** What the agent did, in plain words, from its tool log (the reply itself is not part of it). */
export function actionsTaken(d: ReplyDraft): string[] {
  const done = new Set(d.tool_log.filter((t) => t.ok).map((t) => t.name));
  const out: string[] = [];
  if (done.has("record_payment_promise")) out.push("Recorded a payment promise");
  if (done.has("notify_ar_team")) out.push("Raised a case for the AR team");
  if (done.has("flag_account")) out.push("Flagged the account");
  const lookups = d.tool_log.filter((t) => /^(check_|search_|get_(invoice|payment))/.test(t.name));
  if (lookups.length) out.push(`${lookups.length} Zoho lookup${lookups.length > 1 ? "s" : ""}`);
  if (d.tool_log.some((t) => !t.ok)) out.push("A tool failed: check before approving");
  return out;
}

/** A draft that deserves a closer look before approval. */
export function needsCloseLook(d: ReplyDraft): boolean {
  return d.guard_notes.length > 0 || d.tool_log.some((t) => !t.ok);
}
