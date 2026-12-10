import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { engineAction, engineView } from "../src/lib/engine-proxy";

const CORE = "https://core.example";
type Call = { url: string; init?: RequestInit };
let calls: Call[] = [];

beforeEach(() => {
  calls = [];
  process.env["CORE_URL"] = CORE;
  process.env["CORE_API_KEY"] = "k";
  vi.stubGlobal(
    "fetch",
    vi.fn(async (url: string, init?: RequestInit) => {
      calls.push({ url: String(url), ...(init ? { init } : {}) });
      if (String(url).endsWith(".csv"))
        return new Response("Payer,x\n", {
          headers: { "content-disposition": "attachment; filename=a.csv" },
        });
      return Response.json({ items: [], ok: true });
    }),
  );
});
afterEach(() => {
  vi.unstubAllGlobals();
  delete process.env["CORE_URL"];
  delete process.env["CORE_API_KEY"];
});

const hdr = (c: Call) => c.init?.headers as Record<string, string>;

describe("engine views", () => {
  it("answers configured:false and calls nothing when the backend is not set up", async () => {
    delete process.env["CORE_URL"];
    const res = await engineView("status", new URLSearchParams());
    expect(await res.json()).toEqual({ configured: false });
    expect(calls).toHaveLength(0);
  });
  it("refuses a view that is not on the list", async () => {
    expect((await engineView("kill-switch", new URLSearchParams())).status).toBe(400);
    expect(calls).toHaveLength(0);
  });
  it("passes only the known safe filters through to the queue", async () => {
    await engineView(
      "queue",
      new URLSearchParams("status=SENT&kind=TEXT&q=famous&evil=1&cycle_id=../x"),
    );
    expect(calls[0]!.url).toBe(`${CORE}/v1/engine/queue?status=SENT&kind=TEXT&q=famous`);
  });
  it("reads readiness and the shadow comparison from the backend, read-only", async () => {
    await engineView("readiness", new URLSearchParams());
    await engineView("shadow-compare", new URLSearchParams());
    expect(calls.map((c) => [c.url, c.init?.method])).toEqual([
      [`${CORE}/v1/engine/readiness`, "GET"],
      [`${CORE}/v1/engine/shadow-compare`, "GET"],
    ]);
  });
  it("reads the week's contact plan from the backend, read-only", async () => {
    await engineView("plan", new URLSearchParams());
    expect(calls.map((c) => [c.url, c.init?.method])).toEqual([[`${CORE}/v1/engine/plan`, "GET"]]);
  });
  it("hands the weekly CSV through as a download", async () => {
    const res = await engineView("weekly.csv", new URLSearchParams());
    expect(res.headers.get("content-type")).toBe("text/csv");
    expect(res.headers.get("content-disposition")).toContain("a.csv");
  });
});

describe("engine actions", () => {
  it("needs a name for every action", async () => {
    const res = await engineAction({ action: "kill-switch", key: "all", on: true, reason: "x" });
    expect(res.status).toBe(400);
    expect(calls).toHaveLength(0);
  });
  it("switches a kill switch as the named person with a reason", async () => {
    const res = await engineAction({
      action: "kill-switch",
      key: "voice",
      on: true,
      reason: " stop calls ",
      who: "Prince",
    });
    expect(res.status).toBe(200);
    expect(calls[0]!.url).toBe(`${CORE}/v1/engine/kill-switch`);
    expect(JSON.parse(String(calls[0]!.init?.body))).toEqual({
      key: "voice",
      on: true,
      reason: "stop calls",
    });
    expect(decodeURIComponent(hdr(calls[0]!)["X-Acting-User"]!)).toBe("Prince");
  });
  it("refuses an unknown switch, a missing reason and a non-boolean", async () => {
    for (const bad of [
      { key: "everything", on: true, reason: "r" },
      { key: "all", on: true, reason: "  " },
      { key: "all", on: "yes", reason: "r" },
    ])
      expect((await engineAction({ action: "kill-switch", who: "P", ...bad })).status).toBe(400);
    expect(calls).toHaveLength(0);
  });
  it("posts Call again and dismiss to the matching backend row only", async () => {
    await engineAction({ action: "call-again", id: 12, who: "Ana" });
    await engineAction({ action: "resolve-alert", id: 5, who: "Ana" });
    expect(calls.map((c) => c.url)).toEqual([
      `${CORE}/v1/engine/queue/12/call-again`,
      `${CORE}/v1/engine/alerts/5/resolve`,
    ]);
    expect((await engineAction({ action: "call-again", id: "12; drop", who: "Ana" })).status).toBe(
      400,
    );
    expect((await engineAction({ action: "delete-everything", who: "Ana" })).status).toBe(400);
  });
});
