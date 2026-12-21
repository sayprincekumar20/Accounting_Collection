import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { salesDecision, salesPath, salesView } from "../src/lib/sales-proxy";
import {
  ACTION_LABEL,
  canDecide,
  decisionWords,
  longDate,
  pesos,
  salesDate,
  STATUS_LABEL,
} from "../src/lib/sales-format";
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
  it("passes only status, search and page to the orders list", () => {
    expect(salesPath("orders", new URLSearchParams("status=held&q=ACME&page=2&evil=1"))).toBe(
      "/v1/sales/orders?status=held&q=ACME&page=2",
    );
    expect(salesPath("orders", new URLSearchParams("status=HELD;x"))).toBe("/v1/sales/orders");
  });
  it("builds the detail path only for a safe id and refuses unknown views", () => {
    expect(salesPath("order", new URLSearchParams("id=40318000000535943"))).toBe(
      "/v1/sales/orders/40318000000535943",
    );
    expect(salesPath("order", new URLSearchParams("id=../settings"))).toBeNull();
    expect(salesPath("status", new URLSearchParams())).toBe("/v1/sales/status");
    expect(salesPath("customers", new URLSearchParams("q=acme"))).toBeNull();
  });
});

describe("sales views", () => {
  it("answers configured:false without calling anything when the backend is not set up", async () => {
    delete process.env["CORE_URL"];
    expect(await (await salesView("orders", new URLSearchParams())).json()).toEqual({
      configured: false,
    });
    expect(calls).toHaveLength(0);
  });
  it("reads the backend's copy with GET", async () => {
    await salesView("orders", new URLSearchParams("status=held"));
    expect(calls.map((c) => [c.url, c.init?.method])).toEqual([
      [`${CORE}/v1/sales/orders?status=held`, "GET"],
    ]);
  });
  it("passes a missing order on as 404", async () => {
    answer = () => Response.json({ detail: "not received" }, { status: 404 });
    expect((await salesView("order", new URLSearchParams("id=1"))).status).toBe(404);
  });
});

describe("sales decisions", () => {
  it("sends the decision with the reason and the person's name", async () => {
    answer = () => Response.json({ decision: { state: "sent" } });
    const res = await salesDecision({
      id: "40318000000535943",
      action: "release",
      reason: "  Paid on Dec 14 ",
      who: "Maria Santos",
    });
    expect(res.status).toBe(200);
    expect(calls).toHaveLength(1);
    expect(calls[0]!.url).toBe(`${CORE}/v1/sales/orders/40318000000535943/decision`);
    expect(calls[0]!.init?.method).toBe("POST");
    expect(JSON.parse(String(calls[0]!.init?.body))).toEqual({
      action: "release",
      reason: "Paid on Dec 14",
    });
    expect(hdr(calls[0]!)["X-Acting-User"]).toBe("Maria%20Santos");
  });
  it("re-check needs no reason; keep on hold does", async () => {
    expect((await salesDecision({ id: "1", action: "recheck_balance", who: "M" })).status).toBe(
      200,
    );
    expect((await salesDecision({ id: "1", action: "keep_on_hold", who: "M" })).status).toBe(400);
  });
  it("refuses a missing name, a short reason, a bad id or another action, calling nothing", async () => {
    calls = [];
    expect((await salesDecision({ id: "1", action: "release", reason: "paid" })).status).toBe(400);
    expect(
      (await salesDecision({ id: "1", action: "release", who: "M", reason: "x" })).status,
    ).toBe(400);
    expect(
      (await salesDecision({ id: "../x", action: "release", who: "M", reason: "paid" })).status,
    ).toBe(400);
    expect((await salesDecision({ id: "1", action: "void", who: "M" })).status).toBe(400);
    expect(calls).toHaveLength(0);
  });
  it("passes the backend's refusal on with its reason", async () => {
    answer = () => Response.json({ detail: "This order is no longer on hold" }, { status: 409 });
    const res = await salesDecision({ id: "1", action: "recheck_balance", who: "M" });
    expect(res.status).toBe(409);
    expect(await res.json()).toEqual({ error: "This order is no longer on hold" });
  });
});

describe("sales page helpers and menu", () => {
  it("writes dates and pesos the Sales Platform's way", () => {
    expect(longDate("2026-12-15")).toBe("December 15, 2026");
    expect(salesDate("2026-12-09T16:37:00+08:00", true)).toBe("9 Dec 2026, 16:37");
    expect(pesos(483066.55)).toBe("₱ 483,066.55");
    expect(pesos(null)).toBe("—");
    expect(STATUS_LABEL["held"]).toBe("On hold (AR)");
    expect(ACTION_LABEL["keep_on_hold"]).toBe("Keep on hold");
  });
  it("allows a decision only on a held order with nothing on its way", () => {
    expect(canDecide({ held: true, pending_decision: null })).toBe(true);
    expect(canDecide({ held: true, pending_decision: { state: "sent" } })).toBe(false);
    expect(canDecide({ held: false, pending_decision: null })).toBe(false);
  });
  it("says where a decision stands", () => {
    const d = { attempts: 2, result_message: "", last_error: "" };
    expect(decisionWords({ ...d, state: "sent" }).tone).toBe("wait");
    expect(decisionWords({ ...d, state: "sending" }).text).toContain("retrying automatically");
    expect(decisionWords({ ...d, state: "applied" }).text).toBe("Done in the Sales Platform");
    expect(
      decisionWords({ ...d, state: "rejected", result_message: "Order was voided" }).text,
    ).toBe("Not applied by the Sales Platform: Order was voided");
  });
  it("has one Sales orders menu entry", () => {
    expect(groupFor("/sales-orders")!.label).toBe("Sales orders");
  });
});
