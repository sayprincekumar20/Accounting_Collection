// Display helpers for the Sales orders page. Pure: unit-tested in tests/sales-proxy.test.ts.

export const STATUS_LABEL: Record<string, string> = {
  draft: "Draft",
  for_approval: "For approval",
  confirmed: "Confirmed",
  delivered: "Delivered",
  held: "On hold (AR)",
  not_on_hold: "No longer on hold",
  void: "Void",
  retired: "Retired",
};

/** "2026-12-15" (or a timestamp) as "December 15, 2026"; anything else as it came. */
export function longDate(v: string): string {
  const m = /^(\d{4})-(\d{2})-(\d{2})/.exec(v || "");
  if (!m) return v || "—";
  const months = [
    "January",
    "February",
    "March",
    "April",
    "May",
    "June",
    "July",
    "August",
    "September",
    "October",
    "November",
    "December",
  ];
  return `${months.at(Number(m[2]) - 1) ?? m[2]} ${Number(m[3])}, ${m[1]}`;
}

const SHORT = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
/** The Sales Platform's own style: "9 Dec 2026", and "9 Dec 2026, 16:37" when there is a time. */
export function salesDate(v: string, withTime = false): string {
  const m = /^(\d{4})-(\d{2})-(\d{2})(?:[T ](\d{2}):(\d{2}))?/.exec(v || "");
  if (!m) return v || "—";
  const day = `${Number(m[3])} ${SHORT.at(Number(m[2]) - 1) ?? m[2]} ${m[1]}`;
  return withTime && m[4] ? `${day}, ${m[4]}:${m[5]}` : day;
}

/** Pesos the way the Sales Platform writes them: "₱ 10,000.00". */
export function pesos(v: number | null | undefined): string {
  if (v === null || v === undefined) return "—";
  return `₱ ${Number(v).toLocaleString("en-PH", { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;
}

/** The AR team can decide on an order only while it is held and no earlier decision is still on its way. */
export function canDecide(order: { held: boolean; pending_decision: unknown }): boolean {
  return order.held && !order.pending_decision;
}

export const ACTION_LABEL: Record<string, string> = {
  release: "Release",
  keep_on_hold: "Keep on hold",
  recheck_balance: "Re-check balance",
};

/** Where a decision stands, in words for the AR team. */
export function decisionWords(d: {
  state: string;
  attempts: number;
  result_message: string;
  last_error: string;
}): { text: string; tone: "wait" | "ok" | "bad" } {
  if (d.state === "applied") return { text: "Done in the Sales Platform", tone: "ok" };
  if (d.state === "rejected")
    return {
      text: `Not applied by the Sales Platform${d.result_message ? `: ${d.result_message}` : ""}`,
      tone: "bad",
    };
  if (d.state === "failed")
    return {
      text: `Could not be delivered${d.last_error ? ` (${d.last_error})` : ""}. Decide again or tell the Sales team.`,
      tone: "bad",
    };
  if (d.state === "sent")
    return { text: "Sent to the Sales Platform, waiting for its confirmation", tone: "wait" };
  return {
    text: `Not delivered yet, retrying automatically (try ${d.attempts})`,
    tone: "wait",
  };
}
