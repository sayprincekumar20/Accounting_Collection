import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

vi.mock("../src/lib/env", () => ({ getEnv: async (k: string) => process.env[k] }));

import { authConfig, createSessionToken, SESSION_COOKIE, sessionFor } from "../src/lib/auth";
import { purchasesPath, purchasesView, saveBill } from "../src/lib/purchases-proxy";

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

describe("saving a draft bill", () => {
  const H = {
    "sec-fetch-site": "same-origin",
    "content-type": "application/json",
  };
  const env = {
    DASHBOARD_USER: "team",
    DASHBOARD_PASSWORD: "pw",
    DASHBOARD_SESSION_SECRET: "s",
    DASHBOARD_AR_USER: "ar",
    DASHBOARD_AR_PASSWORD: "ar-pw",
    DASHBOARD_EMPLOYEES: `Maria Santos|maria|purchases|100000.${"0".repeat(32)}.${"a".repeat(64)}`,
    PURCHASES_URL: "http://purchases",
    PURCHASES_API_KEY: "k",
  };
  let cookie = "";
  const calls: [string, RequestInit][] = [];
  let answer: () => Promise<Response>;
  const send = (body: unknown, headers: Record<string, string> = {}) =>
    saveBill(
      new Request("https://hub.example/api/purchases/bills", {
        method: "POST",
        headers: { ...H, cookie, ...headers },
        body: typeof body === "string" ? body : JSON.stringify(body),
      }),
    );
  beforeEach(async () => {
    Object.assign(process.env, env);
    calls.length = 0;
    answer = async () => Response.json({ saved: true, id: 7 });
    vi.stubGlobal("fetch", (url: string, init: RequestInit) => {
      calls.push([url, init]);
      return answer();
    });
    const cfg = authConfig(env)!;
    const who = { team: "purchases" as const, login: "maria", name: "Maria Santos" };
    cookie = `${SESSION_COOKIE}=${await sessionFor(cfg, who)}`;
  });
  afterEach(() => {
    vi.unstubAllGlobals();
    for (const k of Object.keys(env)) delete process.env[k];
  });

  it("sends the employee's name from the session, never from the browser", async () => {
    const r = await send({ form: { bill_number: "1" } }, { "x-acting-user": "Someone Else" });
    expect(await r.json()).toEqual({ saved: true, id: 7 });
    const [url, init] = calls[0]!;
    expect([url, init.method]).toEqual(["http://purchases/v1/purchases/bills", "POST"]);
    expect(init.headers).toMatchObject({ "X-Acting-User": "Maria%20Santos", "X-Acting-Login": "maria" }); // prettier-ignore
    await send({ id: 12, form: {} });
    expect([calls[1]![0], calls[1]![1].method]).toEqual([
      "http://purchases/v1/purchases/bills/12",
      "PUT",
    ]);
  });
  it("lets the shared admin login save, and says so on the audit trail", async () => {
    cookie = `${SESSION_COOKIE}=${await createSessionToken(authConfig(env)!)}`;
    expect((await send({ form: {} })).status).toBe(200);
    expect(calls[0]![1].headers).toMatchObject({
      "X-Acting-User": encodeURIComponent("Admin (shared login)"),
      "X-Acting-Login": "team",
    });
  });
  it("refuses the other shared logins, nobody, and other sites", async () => {
    const mine = cookie;
    cookie = `${SESSION_COOKIE}=${await createSessionToken(authConfig(process.env)!, "ar")}`;
    expect((await send({ form: {} })).status).toBe(403);
    cookie = "";
    expect((await send({ form: {} })).status).toBe(403);
    cookie = mine;
    expect((await send({ form: {} }, { "sec-fetch-site": "cross-site" })).status).toBe(403);
    expect((await send({ form: {} }, { "sec-fetch-site": "", origin: "https://evil.example" })).status).toBe(403); // prettier-ignore
    expect(calls).toHaveLength(0);
  });
  it("refuses a bad id or body", async () => {
    for (const b of ["{", { id: "1/submit", form: {} }, { form: null }, []])
      expect((await send(b)).status).toBe(400);
    expect(calls).toHaveLength(0);
  });
  it("passes the service's reason on, and says 'may or may not be saved' when there is no answer", async () => {
    answer = async () => Response.json({ detail: "Only draft bills", code: "refused" }, { status: 422 }); // prettier-ignore
    expect(await (await send({ id: 1, form: {} })).json()).toEqual({ error: "Only draft bills", code: "refused" }); // prettier-ignore
    answer = async () => Response.json({ detail: [{ loc: ["body", "lines", 0, "rate"], msg: "bad" }] }, { status: 422 }); // prettier-ignore
    expect((await (await send({ form: {} })).json()).error).toBe("Please check line 1, rate: bad");
    answer = () => Promise.reject(new Error("timeout"));
    const r = await send({ form: {} });
    expect([r.status, (await r.json()).code]).toEqual([504, "unclear"]);
    answer = async () => new Response("Internal Server Error", { status: 500 });
    expect((await (await send({ form: {} })).json()).code).toBe("unclear");
  });
});

it("the bill form's views", () => {
  expect(purchasesPath(qs({ view: "bill-options" }))).toBe("/v1/purchases/bills/form-options");
  expect(purchasesPath(qs({ view: "bill-form", id: "4" }))).toBe("/v1/purchases/bills/4/form");
  expect(purchasesPath(qs({ view: "bill-form", id: "x" }))).toBeNull();
  expect(purchasesPath(qs({ view: "lookup", kind: "vendors", q: "Señor & Co" }))).toBe(
    "/v1/purchases/bills/lookup/vendors?q=Se%C3%B1or+%26+Co",
  );
  expect(purchasesPath(qs({ view: "lookup", kind: "accounts" }))).toBeNull();
});
