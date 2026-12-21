import { describe, expect, it } from "vitest";
import { sectionBreakdown } from "../src/lib/approval-sections";

const c = (overdue: number, total: number, multibranch = false) => ({
  overdue,
  total,
  multibranch,
});

describe("Collection Approvals: clients and amounts per section", () => {
  it("splits into Overdue, Current only and 5+ branches, each with its clients and amount", () => {
    expect(
      sectionBreakdown([c(100, 150), c(0, 40), c(0, 60), c(500, 900, true), c(0, 30, true)]),
    ).toEqual([
      { key: "OVERDUE", label: "Overdue", clients: 1, amount: 150 },
      { key: "CURRENT", label: "Current only", clients: 2, amount: 100 },
      { key: "MULTI", label: "5+ branches (PDF only)", clients: 2, amount: 930 },
    ]);
  });
  it("keeps every section, with zero, when it is empty", () => {
    expect(sectionBreakdown([]).map((s) => [s.key, s.clients, s.amount])).toEqual([
      ["OVERDUE", 0, 0],
      ["CURRENT", 0, 0],
      ["MULTI", 0, 0],
    ]);
  });
});
