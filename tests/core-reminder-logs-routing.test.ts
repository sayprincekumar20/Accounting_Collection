import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

vi.mock("../src/lib/env", () => ({
  getEnv: async (k: string) => (k === "N8N_API_KEY" ? "test-key" : process.env[k]),
}));

const CORE = "https://core.example";
const MESSAGE_LOGS = "a32Z5oGcNi0xzefb";
const DAILY_RUNS = "BVGj7FvvvVsg1QxY";
const CALL_REPORTS = "bqDZYdPyb3JaFAsM";

let urls: string[] = [];
let mode: "n8n" | "shadow" | "core" = "n8n";
let coreDown = false;
let n8nDown = false;

beforeEach(() => {
  urls = [];
  mode = "n8n";
  coreDown = false;
  n8nDown = false;
  process.env["CORE_URL"] = CORE + "/";
  process.env["CORE_API_KEY"] = "core-key";
  vi.resetModules();
  vi.stubGlobal(
    "fetch",
    vi.fn(async (url: string) => {
      urls.push(String(url));
      if (String(url) === `${CORE}/v1/switches`)
        return Response.json({ items: [{ key: "wave4.reminders", mode }] });
      if (String(url).startsWith(`${CORE}/v1/compat/tables/`)) {
        if (coreDown) throw new Error("connect ECONNREFUSED");
        const name = String(url).split("/").pop();
        const row =
          name === "daily_run_logs"
            ? { source: "core", run_date: "2026-12-03", timestamp: new Date().toISOString() }
            : { source: "core", timestamp: new Date().toISOString() };
        return Response.json({ rows: name === "call_reports" ? [] : [row] });
      }
      if (n8nDown) return new Response("no key", { status: 401 });
      const old = String(url).includes("BVGj7FvvvVsg1QxY")
        ? [
            { source: "n8n", run_date: "2026-12-03", timestamp: new Date().toISOString() },
            { source: "n8n", run_date: "2026-11-26", timestamp: new Date().toISOString() },
          ]
        : [{ source: "n8n", timestamp: new Date().toISOString() }];
      return Response.json({ data: old, nextCursor: null });
    }),
  );
});
afterEach(() => {
  vi.unstubAllGlobals();
  delete process.env["CORE_URL"];
  delete process.env["CORE_API_KEY"];
});

const read = async (id: string) => {
  const mod = await import("../src/lib/n8n-datatable");
  const r = await mod.fetchDataTable<{ source: string; run_date?: string }>(id, { fresh: true });
  return r.rows;
};
const sources = async (id: string) => (await read(id)).map((x) => x.source).sort();
const coreCalls = () => urls.filter((u) => u.startsWith(`${CORE}/v1/compat/tables/`));

describe("Reminder logs: which engine message_logs, daily_run_logs and call_reports come from", () => {
  it("on n8n and in shadow they read n8n only", async () => {
    expect(await sources(MESSAGE_LOGS)).toEqual(["n8n"]);
    mode = "shadow";
    expect(await sources(DAILY_RUNS)).toEqual(["n8n", "n8n"]);
    expect(coreCalls()).toHaveLength(0);
  });

  it("on core only the backend is read: it already serves n8n's history, so nothing shows twice", async () => {
    mode = "core";
    expect(await sources(MESSAGE_LOGS)).toEqual(["core"]);
    expect(await sources(DAILY_RUNS)).toEqual(["core"]);
    expect(await sources(CALL_REPORTS)).toEqual([]);
    expect(urls.some((u) => u.includes("n8n.cloud"))).toBe(false);
  });

  it("without an n8n key (n8n retired) the backend's rows alone are used", async () => {
    mode = "core";
    n8nDown = true;
    expect(await sources(MESSAGE_LOGS)).toEqual(["core"]);
  });

  it("if the backend cannot answer, it falls back to n8n (the rollback path)", async () => {
    mode = "core";
    coreDown = true;
    expect(await sources(MESSAGE_LOGS)).toEqual(["n8n"]);
  });
});

describe("Reminder queue table (read by the AI assistant)", () => {
  const QUEUE = "LixqhIFzsJKk3dll";
  it("on core it is the backend's queue of this week, not n8n's old table", async () => {
    mode = "core";
    const real = vi.mocked(fetch).getMockImplementation()!;
    vi.mocked(fetch).mockImplementation(async (url: string | URL | Request, init?: RequestInit) =>
      String(url) === `${CORE}/v1/compat/queue`
        ? Response.json({ queue: [{ source: "core", client_id: "A", queue_status: "PENDING" }] })
        : real(url as string, init),
    );
    expect(await sources(QUEUE)).toEqual(["core"]);
    expect(urls.some((u) => u.includes("n8n.cloud"))).toBe(false);
  });
  it("on n8n it stays n8n's table", async () => {
    expect(await sources(QUEUE)).toEqual(["n8n"]);
  });
});

describe("Health table (assistant home card, issue diagnosis)", () => {
  const HEALTH = "vu4Ar3YK7tj0VaKy";
  it("on core it is the engine's alerts, open and resolved, each with its status", async () => {
    mode = "core";
    const real = vi.mocked(fetch).getMockImplementation()!;
    vi.mocked(fetch).mockImplementation(async (url: string | URL | Request, init?: RequestInit) => {
      const u = String(url);
      if (u === `${CORE}/v1/engine/alerts?status=open`)
        return Response.json({ items: [{ title: "SMS phone offline", severity: "urgent" }] });
      if (u === `${CORE}/v1/engine/alerts?status=resolved`)
        return Response.json({ items: [{ title: "Old", severity: "info" }] });
      return real(u, init);
    });
    const mod = await import("../src/lib/n8n-datatable");
    const r = await mod.fetchDataTable<{ title: string; status: string }>(HEALTH, { fresh: true });
    expect(r.rows.map((x) => [x.title, x.status])).toEqual([
      ["SMS phone offline", "open"],
      ["Old", "resolved"],
    ]);
    expect(urls.some((u) => u.includes("n8n.cloud"))).toBe(false);
  });
});
