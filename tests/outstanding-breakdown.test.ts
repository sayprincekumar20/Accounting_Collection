// Total outstanding on the Overview, split the way the Reminders pages split it (Prince, 16 Dec).
import { describe, expect, it } from "vitest";
import { outstandingBreakdown } from "../src/lib/outstanding-breakdown";

const c = (id: string, overdue: number, current: number, extra: Record<string, unknown> = {}) => ({
  client_id: id, client_name: id, overdue, current, total: overdue + current, multibranch: false,
  internal_account: false, employee_account: false, sales_team: true as boolean | null, ...extra,
}); // prettier-ignore

describe("outstandingBreakdown", () => {
  it("splits clients into Overdue, Current only, 5+ branches and Other accounts, each with its clients and amount", () => {
    const rows = outstandingBreakdown([
      c("A", 100, 50),
      c("B", 0, 70),
      c("C", 10, 0, { multibranch: true }),
      c("D", 5, 5, { internal_account: true }),
      c("E", 0, 20, { sales_team: false }),
      c("F", 1, 0, { employee_account: true, multibranch: true }), // other accounts first
    ]);
    expect(rows.map((r) => [r.label, r.clients, r.amount])).toEqual([
      ["Overdue", 1, 150],
      ["Current only", 1, 70],
      ["5+ branches (PDF only)", 1, 10],
      ["Other accounts", 3, 31],
    ]);
  });
  it("gives zero rows when there is nothing", () => {
    expect(outstandingBreakdown([]).every((r) => r.clients === 0 && r.amount === 0)).toBe(true);
  });
});
