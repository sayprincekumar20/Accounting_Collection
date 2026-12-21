import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

vi.mock("../src/lib/env", () => ({ getEnv: async (k: string) => process.env[k] }));

import { purchasesPath, purchasesView } from "../src/lib/purchases-proxy";

const qs = (o: Record<string, string>) => new URLSearchParams(o);

describe("purchasesPath", () => {
  it("lists with checked filters only", () => {
    expect(
      purchasesPath(
        qs({
          module: "bills",
          q: "BILL-1",
          status: "open",
          sort: "-date",
          page: "2",
          per_page: "50",
        }),
      ),
    ).toBe("/v1/purchases/bills?q=BILL-1&status=open&sort=-date&page=2&per_page=50");
    expect(purchasesPath(qs({ module: "bills", date_from: "2026-01-01" }))).toBe(
      "/v1/purchases/bills?date_from=2026-01-01",
    );
  });

  it("records, vendor transactions and sync status", () => {
    expect(purchasesPath(qs({ view: "record", module: "bills", id: "12" }))).toBe(
      "/v1/purchases/bills/12",
    );
    expect(purchasesPath(qs({ view: "transactions", module: "vendors", id: "5" }))).toBe(
      "/v1/purchases/vendors/5/transactions",
    );
    expect(purchasesPath(qs({ view: "status" }))).toBe("/v1/purchases/sync/status");
    expect(purchasesPath(qs({ view: "summary" }))).toBe("/v1/purchases/summary/bills");
  });

  it("refuses unknown modules, bad ids and bad filters", () => {
    expect(purchasesPath(qs({ module: "invoices" }))).toBeNull();
    expect(purchasesPath(qs({ view: "record", module: "bills", id: "1/../2" }))).toBeNull();
    expect(purchasesPath(qs({ view: "transactions", module: "bills", id: "1" }))).toBeNull();
    expect(purchasesPath(qs({ module: "bills", sort: "raw;drop" }))).toBeNull();
    expect(purchasesPath(qs({ module: "bills", per_page: "5000" }))).toBeNull();
    expect(purchasesPath(qs({ module: "bills", date_from: "yesterday" }))).toBeNull();
    expect(purchasesPath(qs({ view: "write", module: "bills" }))).toBeNull();
  });
});

describe("purchasesView", () => {
  let calls: { url: string; init: RequestInit }[] = [];
  beforeEach(() => {
    calls = [];
    vi.stubGlobal(
      "fetch",
      vi.fn(async (url: string, init: RequestInit) => {
        calls.push({ url: String(url), init });
        return new Response('{"total":1,"items":[]}', { status: 200 });
      }),
    );
  });
  afterEach(() => {
    vi.unstubAllGlobals();
    delete process.env["PURCHASES_URL"];
    delete process.env["PURCHASES_API_KEY"];
  });

  it("says not configured without the address and key, and calls nothing", async () => {
    const res = await purchasesView(qs({ module: "bills" }));
    expect(await res.json()).toEqual({ configured: false });
    expect(calls).toHaveLength(0);
  });

  it("reads the service with its key (never sent to the browser)", async () => {
    process.env["PURCHASES_URL"] = "http://rgf-purchases-prod-api:8000/";
    process.env["PURCHASES_API_KEY"] = "pk";
    const res = await purchasesView(qs({ module: "vendors", q: "acme" }));
    expect(res.status).toBe(200);
    expect(calls[0]!.url).toBe("http://rgf-purchases-prod-api:8000/v1/purchases/vendors?q=acme");
    expect((calls[0]!.init.headers as Record<string, string>)["X-API-Key"]).toBe("pk");
    expect(await res.text()).not.toContain("pk");
  });

  it("a bad request is refused before calling the service", async () => {
    process.env["PURCHASES_URL"] = "http://x";
    process.env["PURCHASES_API_KEY"] = "pk";
    expect((await purchasesView(qs({ module: "nope" }))).status).toBe(400);
    expect(calls).toHaveLength(0);
  });
});
