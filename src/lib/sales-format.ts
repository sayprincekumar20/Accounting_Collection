// Display helpers for the Sales Orders page. Pure: unit-tested in tests/sales-proxy.test.ts.

export const STATUS_LABEL: Record<string, string> = {
  draft: "Draft",
  for_approval: "For approval",
  confirmed: "Confirmed",
  delivered: "Delivered",
  held: "On hold",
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
