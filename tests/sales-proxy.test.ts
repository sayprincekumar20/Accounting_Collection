import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { salesAction, salesPath, salesView } from "../src/lib/sales-proxy";
import { canDo, longDate, pesos, salesDate, STATUS_LABEL } from "../src/lib/sales-format";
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
    expect(STATUS_LABEL["held"]).toBe("On hold (AR)");
    expect(salesDate("2026-12-09T16:37:00", true)).toBe("9 Dec 2026, 16:37");
    expect(salesDate("2026-12-10")).toBe("10 Dec 2026");
    expect(pesos(483066.55)).toBe("₱ 483,066.55");
    expect(pesos(null)).toBe("—");
  });
  it("shows Release and Re-check only when the Sales Platform allows them", () => {
    expect(canDo({ status: "held", allowed_actions: ["release"] }, "release")).toBe(true);
    expect(canDo({ status: "held", allowed_actions: ["release"] }, "recheck-balance")).toBe(false);
    expect(canDo({ status: "confirmed", allowed_actions: null }, "release")).toBe(false);
    expect(canDo({ status: "held", allowed_actions: null }, "recheck-balance")).toBe(true);
  });
  it("has one Sales Orders menu entry", () => {
    const g = groupFor("/sales-orders")!;
    expect(g.label).toBe("Sales Orders");
    expect(g.tabs).toEqual([]);
  });
});

describe("sales actions", () => {
  it("releases with the reason, the person's name and the idempotency key", async () => {
    answer = () => Response.json({ order: { status: "confirmed" } });
    const res = await salesAction({
      action: "release",
      id: "9001",
      reason: "  Paid on Dec 14 ",
      who: "Maria Santos",
      key: "0b0c-1234-abcd",
    });
    expect(res.status).toBe(200);
    expect(calls).toHaveLength(1);
    expect(calls[0]!.url).toBe(`${CORE}/v1/sales/orders/9001/release`);
    expect(calls[0]!.init?.method).toBe("POST");
    expect(JSON.parse(String(calls[0]!.init?.body))).toEqual({ reason: "Paid on Dec 14" });
    expect(hdr(calls[0]!)["X-Acting-User"]).toBe("Maria%20Santos");
    expect(hdr(calls[0]!)["Idempotency-Key"]).toBe("0b0c-1234-abcd");
  });
  it("re-checks the balance without a body", async () => {
    await salesAction({ action: "recheck-balance", id: "9001", who: "M" });
    expect(calls[0]!.url).toBe(`${CORE}/v1/sales/orders/9001/recheck-balance`);
  });
  it("refuses a missing name, a short reason, a bad id or another action, calling nothing", async () => {
    expect((await salesAction({ action: "release", id: "9001", reason: "paid" })).status).toBe(400);
    expect(
      (await salesAction({ action: "release", id: "9001", who: "M", reason: "x" })).status,
    ).toBe(400);
    expect(
      (await salesAction({ action: "release", id: "../x", who: "M", reason: "paid" })).status,
    ).toBe(400);
    expect((await salesAction({ action: "void", id: "9001", who: "M" })).status).toBe(400);
    expect(calls).toHaveLength(0);
  });
  it("passes the Sales Platform's refusal on as 409", async () => {
    answer = () => Response.json({ detail: "does not allow 'release'" }, { status: 409 });
    const res = await salesAction({ action: "release", id: "9001", who: "M", reason: "paid" });
    expect(res.status).toBe(409);
    expect(await res.json()).toEqual({ error: "does not allow 'release'" });
  });
});
