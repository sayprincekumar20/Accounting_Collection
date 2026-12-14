import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

vi.mock("../src/lib/env", () => ({ getEnv: async (k: string) => process.env[k] }));
const { clearDataTableCache, fetchAllDataTableRows, latestApprovalPerCompany } =
  await import("../src/lib/tables");

// Every table comes from the backend; nothing calls n8n.
let urls: string[] = [];
beforeEach(() => {
  urls = [];
  process.env["CORE_URL"] = "https://core.test";
  process.env["CORE_API_KEY"] = "k";
  vi.stubGlobal(
    "fetch",
    vi.fn(async (url: string) => {
      urls.push(String(url));
      if (String(url).includes("/v1/compat/tables/email_bounces"))
        return Response.json({ rows: [{ client_id: "A___1", address: "a@x.ph" }] });
      return Response.json({ rows: [] });
    }),
  );
});
afterEach(() => {
  vi.unstubAllGlobals();
  clearDataTableCache("mVW2GYHfpumghEeP");
});

describe("tables", () => {
  it("email bounces come from the backend", async () => {
    const rows = await fetchAllDataTableRows("mVW2GYHfpumghEeP");
    expect(rows).toEqual([{ client_id: "A___1", address: "a@x.ph" }]);
    expect(urls).toEqual(["https://core.test/v1/compat/tables/email_bounces"]);
    expect(urls.some((u) => u.includes("n8n"))).toBe(false);
  });

  it("the retired retry queue is empty and asks no one", async () => {
    expect(await fetchAllDataTableRows("OgCEYfz7eGjS3dPz")).toEqual([]);
    expect(urls).toEqual([]);
  });

  it("an unknown table is an error, never a call to n8n", async () => {
    await expect(fetchAllDataTableRows("nope")).rejects.toThrow(/not served by the backend/);
    expect(urls).toEqual([]);
  });

  it("keeps the newest approval of each company", () => {
    const out = latestApprovalPerCompany([
      { company_key: "acme", approved_at: "2026-12-01", excluded_invoices: ["I1"] },
      { company_key: "acme", approved_at: "2026-12-08", excluded_invoices: [] },
    ]);
    expect(out).toEqual([
      { company_key: "acme", approved_at: "2026-12-08", excluded_invoices: "[]" },
    ]);
  });
});
