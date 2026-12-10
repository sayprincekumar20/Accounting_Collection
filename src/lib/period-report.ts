// Daily and weekly (Monday-Sunday, Manila) reports: the sheets built from the backend's /v1/reports answers.
// Pure functions (no fetch), shared by the server route and the page.
import type { Cell } from "./batch-report";

export interface PeriodSummary {
  approvals: { batches: number; clients: number; invoices: number; amount: number };
  texts: {
    sent: number;
    failed: number;
    fallback: number;
    delivered: number;
    by_channel: Record<string, number>;
  };
  calls: { placed: number; picked_up: number; not_reached: number };
  replies: { total: number; by_channel: Record<string, number> };
  promises: number;
  escalations: { opened: number; resolved: number };
  collected: { amount: number; invoices: number };
}

export interface PeriodClient {
  client: string;
  approved: boolean;
  texts_sent: number;
  texts_failed: number;
  fallback: boolean;
  calls: number;
  picked_up: boolean;
  not_reached: boolean;
  replies: number;
  promise_date: string;
  escalated: boolean;
  collected: number;
  test_account: boolean;
}

export interface PeriodAction {
  at: string;
  client: string;
  what: string;
}

const CHANNEL: Record<string, string> = {
  sms: "SMS",
  email: "Email",
  viber: "Viber",
  whatsapp: "WhatsApp",
};
const yn = (b: boolean) => (b ? "Yes" : "No");

/** The figures, one per row; a second value column (last week) when `previous` is given. */
export function summaryRows(title: string, s: PeriodSummary, previous?: PeriodSummary): Cell[][] {
  const lines: [string, (x: PeriodSummary) => number][] = [
    ["Approval batches", (x) => x.approvals.batches],
    ["Clients approved", (x) => x.approvals.clients],
    ["Invoices approved", (x) => x.approvals.invoices],
    ["Amount approved", (x) => x.approvals.amount],
    ["Texts sent", (x) => x.texts.sent],
    ...Object.keys({ ...s.texts.by_channel, ...(previous?.texts.by_channel ?? {}) })
      .sort()
      .map(
        (ch) =>
          [`  by ${CHANNEL[ch] ?? ch}`, (x: PeriodSummary) => x.texts.by_channel[ch] ?? 0] as [
            string,
            (x: PeriodSummary) => number,
          ],
      ),
    ["Texts failed", (x) => x.texts.failed],
    ["Fallback channel used", (x) => x.texts.fallback],
    ["Delivery confirmed", (x) => x.texts.delivered],
    ["Calls placed", (x) => x.calls.placed],
    ["Calls picked up", (x) => x.calls.picked_up],
    ["Not reached by phone", (x) => x.calls.not_reached],
    ["Customer replies", (x) => x.replies.total],
    ["Promises to pay", (x) => x.promises],
    ["Escalations opened", (x) => x.escalations.opened],
    ["Escalations resolved", (x) => x.escalations.resolved],
    ["Invoices paid (approved)", (x) => x.collected.invoices],
    ["Collected on approved invoices", (x) => x.collected.amount],
  ];
  const header = previous ? ["Figure", "This week", "Last week"] : ["Figure", "Value"];
  return [
    [title],
    [],
    header,
    ...lines.map(([label, f]) => (previous ? [label, f(s), f(previous)] : [label, f(s)])),
  ];
}

const DAYS = ["Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat"];
const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
const dayLabel = (ymd: string) => {
  const d = new Date(ymd + "T00:00:00Z");
  return `${DAYS[d.getUTCDay()]} ${MONTHS[d.getUTCMonth()]} ${d.getUTCDate()}`;
};

export function dayRows(days: { date: string; summary: PeriodSummary }[]): Cell[][] {
  return [
    [
      "DAY",
      "APPROVAL BATCHES",
      "CLIENTS APPROVED",
      "TEXTS SENT",
      "TEXTS FAILED",
      "FALLBACK",
      "CALLS",
      "PICKED UP",
      "NOT REACHED",
      "REPLIES",
      "PROMISES",
      "ESCALATIONS",
      "COLLECTED",
    ],
    ...days.map(({ date, summary: s }) => [
      dayLabel(date),
      s.approvals.batches,
      s.approvals.clients,
      s.texts.sent,
      s.texts.failed,
      s.texts.fallback,
      s.calls.placed,
      s.calls.picked_up,
      s.calls.not_reached,
      s.replies.total,
      s.promises,
      s.escalations.opened,
      s.collected.amount,
    ]),
  ];
}

export function clientRows(clients: PeriodClient[]): Cell[][] {
  return [
    [
      "CUSTOMER",
      "APPROVED IN THIS PERIOD",
      "TEXTS SENT",
      "TEXTS FAILED",
      "FALLBACK USED",
      "CALLS",
      "PICKED UP",
      "NOT REACHED",
      "REPLIES",
      "PROMISE DATE",
      "ESCALATED",
      "COLLECTED",
    ],
    ...clients.map((c) => [
      c.test_account ? `${c.client} (test)` : c.client,
      yn(c.approved),
      c.texts_sent,
      c.texts_failed,
      yn(c.fallback),
      c.calls,
      yn(c.picked_up),
      yn(c.not_reached),
      c.replies,
      c.promise_date ? { date: c.promise_date } : "",
      yn(c.escalated),
      c.collected,
    ]),
  ];
}

const manila = (iso: string) =>
  new Date(new Date(iso).getTime() + 8 * 3600000).toISOString().slice(0, 16).replace("T", " ");

export function actionRows(actions: PeriodAction[]): Cell[][] {
  return [
    ["TIME (MANILA)", "CLIENT", "WHAT HAPPENED"],
    ...actions.map((a) => [manila(a.at), a.client, a.what]),
  ];
}

export function periodFileName(kind: "daily" | "weekly", start: string): string {
  if (kind === "daily") return `Daily report - ${start}.xlsx`;
  const end = new Date(Date.parse(start + "T00:00:00Z") + 6 * 86400000).toISOString().slice(0, 10);
  return `Weekly report - ${start} to ${end}.xlsx`;
}
