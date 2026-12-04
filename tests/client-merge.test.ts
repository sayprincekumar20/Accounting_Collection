import { describe, expect, it } from "vitest";
import { mergeApprovalRows, mergeClientRows } from "../src/lib/client-merge";

describe("mergeClientRows", () => {
  it("keeps the Zoho figures and takes only n8n's own fields", () => {
    const zoho = [{ client_id: "ACME___a@b.co", collection_amount: 500, overdue_total: 500 }];
    const n8n = [
      {
        client_id: "ACME___a@b.co",
        status: "ACTIVE",
        collection_amount: 100,
        promise_suppressed_until: "2026-12-10",
        pdf_file_id: "F1",
        id: 7,
      },
    ];
    const [row] = mergeClientRows(zoho, n8n);
    expect(row).toMatchObject({
      collection_amount: 500,
      promise_suppressed_until: "2026-12-10",
      pdf_file_id: "F1",
      id: 7,
    });
  });
  it("finds the n8n row by company when the contact part of the id changed", () => {
    const [row] = mergeClientRows(
      [{ client_id: "ACME___0917" }],
      [{ client_id: "ACME___a@b.co", status: "ACTIVE", promise_suppressed_until: "2026-12-10" }],
    );
    expect(row?.["promise_suppressed_until"]).toBe("2026-12-10");
  });
  it("ignores retired n8n rows and leaves new clients as they are", () => {
    const rows = mergeClientRows(
      [{ client_id: "NEW___x" }, { client_id: "OLD___x" }],
      [{ client_id: "OLD___x", status: "INACTIVE", promise_suppressed_until: "2026-12-10" }],
    );
    expect(rows).toEqual([{ client_id: "NEW___x" }, { client_id: "OLD___x" }]);
  });
});

describe("mergeApprovalRows", () => {
  it("keeps the newest approval of each company and carries the invoice plan", () => {
    const mine = [
      {
        company_key: "acme",
        client_id: "ACME___a@x.ph",
        approved: true,
        approved_at: "2026-12-04T01:00:00Z",
        excluded_invoices: ["INV-2"],
        invoice_plan: { "INV-1": { pdf: true, text: false, call: false } },
      },
    ];
    const n8n = [
      { company_key: "acme", approved: true, approved_at: "2026-12-03T01:00:00Z" },
      { company_key: "beta", approved: true, approved_at: "2026-12-03T02:00:00Z" },
    ];
    const out = mergeApprovalRows(mine, n8n);
    expect(out).toHaveLength(2);
    const acme = out.find((r) => r["company_key"] === "acme")!;
    expect(acme["excluded_invoices"]).toBe('["INV-2"]');
    expect(acme["invoice_plan"]).toEqual({ "INV-1": { pdf: true, text: false, call: false } });
  });
  it("lets an older backend row lose to a newer n8n approval", () => {
    const out = mergeApprovalRows(
      [{ company_key: "acme", approved: true, approved_at: "2026-12-01T00:00:00Z" }],
      [{ company_key: "acme", approved: false, approved_at: "2026-12-04T00:00:00Z" }],
    );
    expect(out[0]!["approved"]).toBe(false);
  });
});
