// Display helpers for the Sales Orders page. Pure: unit-tested in tests/sales-proxy.test.ts.

export const STATUS_LABEL: Record<string, string> = {
  draft: "Draft",
  for_approval: "For approval",
  confirmed: "Confirmed",
  delivered: "Delivered",
  held: "On hold (AR)",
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

/** Can the AR team use this action on this order? The order's own allowed actions decide; a held order whose
 * allowed actions are unknown shows the buttons and the backend asks the Sales Platform before sending. */
export function canDo(
  order: { status: string; allowed_actions: string[] | null },
  action: "release" | "recheck-balance",
): boolean {
  if (order.allowed_actions) return order.allowed_actions.includes(action);
  return order.status === "held";
}
