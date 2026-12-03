import { describe, expect, it } from "vitest";
import { mergeClientRows } from "../src/lib/client-merge";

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
