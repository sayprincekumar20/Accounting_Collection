// Total outstanding split the way the Reminders pages split it: Overdue, Current only, 5+ branches (PDF only) and
// Other accounts (internal, employee-owned, owner not in the Sales Team). Pure: tested in tests/outstanding-breakdown.test.ts.
import { accountClass } from "@/lib/account-class";

export interface BreakdownClient {
  overdue: number;
  total: number;
  multibranch?: boolean;
  internal_account?: boolean;
  employee_account?: boolean;
  sales_team: boolean | null;
}

export interface BreakdownRow {
  key: "overdue" | "current" | "multibranch" | "other";
  label: string;
  clients: number;
  amount: number;
}

const LABELS: [BreakdownRow["key"], string][] = [
  ["overdue", "Overdue"],
  ["current", "Current only"],
  ["multibranch", "5+ branches (PDF only)"],
  ["other", "Other accounts"],
];

/** Each client counts once: Other accounts first, then 5+ branches, then Overdue or Current only. */
export function outstandingBreakdown(clients: BreakdownClient[]): BreakdownRow[] {
  const rows = new Map(
    LABELS.map(([key, label]) => [key, { key, label, clients: 0, amount: 0 } as BreakdownRow]),
  );
  for (const c of clients) {
    const other = accountClass({
      internal_account: c.internal_account === true,
      employee_account: c.employee_account === true,
      sales_team: c.sales_team,
    });
    const key: BreakdownRow["key"] = other
      ? "other"
      : c.multibranch
        ? "multibranch"
        : Number(c.overdue || 0) > 0
          ? "overdue"
          : "current";
    const row = rows.get(key)!;
    row.clients += 1;
    row.amount = Math.round((row.amount + Number(c.total || 0)) * 100) / 100;
  }
  return [...rows.values()];
}
