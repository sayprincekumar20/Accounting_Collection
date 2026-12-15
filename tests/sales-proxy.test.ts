import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { salesPath, salesView } from "../src/lib/sales-proxy";
import { longDate, STATUS_LABEL } from "../src/lib/sales-format";
import { groupFor } from "../src/lib/nav-groups";

const CORE = "https://core.example";
type Call = { url: string; init?: RequestInit };
let calls: Call[] = [];
let answer: () => Response = () => Response.json({ items: [] });

beforeEach(() => {
  calls = [];
  answer = () => Response.json({ items: [] });
  process.env["CORE_URL"] = CORE;
  process.env["CORE_API_KEY"] = "k";
  vi.stubGlobal(
    "fetch",
    vi.fn(async (url: string, init?: RequestInit) => {
      calls.push({ url: String(url), ...(init ? { init } : {}) });
      return answer();
    }),
  );
});
afterEach(() => {
  vi.unstubAllGlobals();
  delete process.env["CORE_URL"];
  delete process.env["CORE_API_KEY"];
});

const hdr = (c: Call) => c.init?.headers as Record<string, string>;

describe("sales paths", () => {
  it("passes only known, well-formed filters to the orders list", () => {
    expect(
      salesPath(
        "orders",
        new URLSearchParams(
          "status=held&q=ACME&delivery_from=2026-12-01&delivery_to=15/12&page=2&evil=1&dir=up",
        ),
      ),
    ).toBe("/v1/sales/orders?status=held&q=ACME&delivery_from=2026-12-01&page=2");
  });
  it("builds the detail and attachment paths only for a safe id", () => {
    expect(salesPath("order", new URLSearchParams("id=9001"))).toBe("/v1/sales/orders/9001");
    expect(salesPath("attachments", new URLSearchParams("id=9001"))).toBe(
      "/v1/sales/orders/9001/attachments",
    );
    expect(salesPath("order", new URLSearchParams("id=../settings"))).toBeNull();
  });
  it("needs three characters for a customer search and refuses unknown views", () => {
    expect(salesPath("customers", new URLSearchParams("q=ac"))).toBeNull();
    expect(salesPath("customers", new URLSearchParams("q=acme"))).toBe(
      "/v1/sales/customers?q=acme",
    );
    expect(salesPath("hold", new URLSearchParams("id=1"))).toBeNull();
    expect(salesPath("settings", new URLSearchParams())).toBeNull();
  });
});

describe("sales views", () => {
  it("answers configured:false without calling anything when the backend is not set up", async () => {
    delete process.env["CORE_URL"];
    const res = await salesView("held", new URLSearchParams());
    expect(await res.json()).toEqual({ configured: false });
    expect(calls).toHaveLength(0);
  });
  it("reads held orders read-only, as the person when their name is known", async () => {
    await salesView("held", new URLSearchParams("who=Maria Santos"));
    expect(calls.map((c) => [c.url, c.init?.method])).toEqual([[`${CORE}/v1/sales/held`, "GET"]]);
    expect(hdr(calls[0]!)["X-Acting-User"]).toBe("Maria%20Santos");
    expect(hdr(calls[0]!)["X-API-Key"]).toBe("k");
  });
  it("shows 'not connected' when the backend has no Sales key (503)", async () => {
    answer = () => Response.json({ detail: "not connected" }, { status: 503 });
    expect(await (await salesView("held", new URLSearchParams())).json()).toEqual({
      configured: false,
    });
  });
  it("passes the backend's reason on when the Sales Platform fails", async () => {
    answer = () =>
      Response.json({ detail: "The Sales Platform refused the integration key" }, { status: 502 });
    const res = await salesView("orders", new URLSearchParams());
    expect(res.status).toBe(502);
    expect(await res.json()).toEqual({ error: "The Sales Platform refused the integration key" });
  });
  it("refuses a bad view before calling the backend", async () => {
    expect((await salesView("order", new URLSearchParams("id=a/b"))).status).toBe(400);
    expect(calls).toHaveLength(0);
  });
});

describe("sales page helpers and menu", () => {
  it("writes dates the Philippine way", () => {
    expect(longDate("2026-12-15")).toBe("December 15, 2026");
    expect(longDate("2026-01-05 10:00:00")).toBe("January 5, 2026");
    expect(longDate("")).toBe("—");
    expect(STATUS_LABEL["held"]).toBe("On hold");
  });
  it("has a Sales Orders entry with On hold and All orders tabs", () => {
    const g = groupFor("/sales-orders")!;
    expect(g.label).toBe("Sales Orders");
    expect(g.tabs.map((t) => t.label)).toEqual(["On hold", "All orders"]);
  });
});
