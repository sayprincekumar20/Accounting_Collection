import { describe, expect, it } from "vitest";
import { branchCounts, MIN_BRANCHES } from "../src/lib/branch-count";

// Same rule as core/app/domain/groups.py branch_counts (Prince, 21 Dec 2026).
const row = (cid: string, parent: string, branches: string[], billed: string[] = []) => ({
  client_id: cid,
  client_name: parent,
  parent_name: parent,
  status: "ACTIVE",
  branch_customer_ids: branches.join(","),
  bill_to_parent_ids: billed.join(","),
});

describe("5+ branches: by parent when Bill to parent is ticked, else per contact", () => {
  it("without Bill to parent, each contact counts only its own branches", () => {
    const rows = [0, 1, 2, 3, 4, 5].map((i) => row(`P___c${i}`, "P", [`b${i}`]));
    expect([...branchCounts(rows).values()]).toEqual([1, 1, 1, 1, 1, 1]);
  });
  it("with Bill to parent, the branches count together under the parent across contacts", () => {
    const rows = [0, 1, 2, 3, 4].map((i) => row(`P___c${i}`, "P", [`b${i}`], [`b${i}`]));
    expect(new Set(branchCounts(rows).values())).toEqual(new Set([MIN_BRANCHES]));
  });
  it("a contact mixing billed and own branches counts the parent's billed ones plus its own", () => {
    const counts = branchCounts([
      row("R___a", "R", ["r1", "r2"], ["r1"]),
      row("R___b", "R", ["r3", "r4", "r5"], ["r3", "r4", "r5"]),
      row("R___c", "R", ["r6", "r7"]),
    ]);
    expect(Object.fromEntries(counts)).toEqual({ R___a: 5, R___b: 4, R___c: 2 });
  });
  it("one contact with five of its own branches is 5+; inactive rows and older rows without the field are handled", () => {
    const counts = branchCounts([
      row("Q___a", "Q", ["q1", "q2", "q3", "q4", "q5"]),
      { ...row("Q___old", "Q", ["q9"], ["q9"]), status: "INACTIVE" },
      { client_id: "S___a", parent_name: "S", branch_customer_ids: "s1,s2" },
    ]);
    expect(Object.fromEntries(counts)).toEqual({ Q___a: 5, S___a: 2 });
  });
});
