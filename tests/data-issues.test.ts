import { describe, expect, it } from "vitest";
import { countByKind, filterIssues, flattenIssues } from "../src/lib/data-issues";

const report = {
  duplicate_crm_accounts: [
    {
      name_key: "nacho king",
      accounts: [
        { zoho_id: "1", name: "NACHO KING CORP.", customer_status: "Active", parent_account: null },
        {
          zoho_id: "2",
          name: "NACHO KING CORPORATION",
          customer_status: "Inactive",
          parent_account: null,
        },
      ],
    },
  ],
  similar_parent_names: [{ a: ["SariSuki Store Inc."], b: ["SariSuki Stores Inc."] }],
  parents_split_over_several_contacts: [
    { parent: "THE BISTRO GROUP", contacts: ["a@x.com", "b@x.com"] },
  ],
  bad_phone: [
    { client: "Royal Dutyfree", client_id: "x", phone: "0288905334304", problem: "too long" },
  ],
  shared_by_unrelated_parents: [
    { contact: "639171939261", parents: ["LANDERS UPTC", "SOUTHEASTASIA RETAIL INC-LANDERS"] },
  ],
};

describe("data issues", () => {
  it("flattens every kind of finding", () => {
    const rows = flattenIssues(report);
    expect(rows).toHaveLength(5);
    expect(countByKind(rows)).toMatchObject({
      duplicate: 1,
      lookalike: 1,
      split: 1,
      phone: 1,
      shared: 1,
      email: 0,
    });
    expect(rows[0]?.what).toBe("NACHO KING CORP. (Active)  and  NACHO KING CORPORATION (Inactive)");
  });
  it("filters by kind and search", () => {
    const rows = flattenIssues(report);
    expect(filterIssues(rows, "phone", "")).toHaveLength(1);
    expect(filterIssues(rows, "all", "landers")).toHaveLength(1);
    expect(filterIssues(rows, "all", "nothing")).toHaveLength(0);
  });
  it("copes with no report", () => {
    expect(flattenIssues(undefined)).toEqual([]);
  });
});
