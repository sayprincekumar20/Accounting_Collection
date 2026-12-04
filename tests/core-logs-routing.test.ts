process.env["N8N_CONTACT_SECRET"] = "test-contact";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

// No real data, no network: every call goes to this stand-in. Nothing here can message or call anyone.
const insertRows = vi.fn(async () => {});
vi.mock("../src/lib/n8n-datatable", () => ({
  RECENT_60_DAYS: { sinceDays: 60, dateColumn: "timestamp" },
  fetchAllDataTableRows: async () => [],
  fetchDataTable: async () => ({ rows: [], truncated: false }),
  clearDataTableCache: () => {},
  truncationHeaders: () => ({}),
  insertDataTableRows: (...a: unknown[]) =>
    (insertRows as (...x: unknown[]) => Promise<void>)(...a),
}));
import { clearSwitchCache } from "../src/lib/core-client";
import { audit } from "../src/lib/assistant/registry";

const CORE = "https://core.example";
type Call = { url: string; init?: RequestInit };
let calls: Call[] = [];
let mode: string | "down" = "n8n";
let coreLog: () => Response | Promise<Response>;
let n8nOk = true;

const by = (part: string) => calls.filter((c) => c.url.includes(part));
const body = (c: Call) => JSON.parse(String(c.init?.body));
const headers = (c: Call) => c.init?.headers as Record<string, string>;
const CTX = { userName: "María Santos", sessionId: "sess-1", page: "/escalations", workingSet: [] };
const run = () =>
  audit(CTX, "diagnose_issue", "read", { issue: "X" }, "OK", "diagnose_issue: SYSTEM X");

beforeEach(() => {
  calls = [];
  mode = "n8n";
  n8nOk = true;
  insertRows.mockClear();
  coreLog = () => Response.json({ ok: true, dry_run: false });
  clearSwitchCache();
  delete process.env["CORE_URL"];
  delete process.env["CORE_API_KEY"];
  vi.stubGlobal(
    "fetch",
    vi.fn(async (url: string, init?: RequestInit) => {
      const u = String(url);
      calls.push({ url: u, ...(init ? { init } : {}) });
      if (u === `${CORE}/v1/switches`) {
        if (mode === "down") throw new Error("connect ECONNREFUSED");
        return Response.json({ items: [{ key: "wave1.logs", mode }] });
      }
      if (u === `${CORE}/v1/dashboard-log`) return coreLog();
      if (u.endsWith("/webhook/dashboard-log"))
        return new Response("{}", { status: n8nOk ? 200 : 500 });
      throw new Error("unexpected fetch " + u);
    }),
  );
});
afterEach(() => vi.unstubAllGlobals());
const configured = () => {
  process.env["CORE_URL"] = CORE;
  process.env["CORE_API_KEY"] = "core-key";
};

describe("The audit log: which engine handles it", () => {
  it("without CORE_URL it is today's behaviour: n8n workflow 24 only", async () => {
    await run();
    expect(by("/webhook/dashboard-log")).toHaveLength(1);
    expect(calls.filter((c) => c.url.startsWith(CORE))).toHaveLength(0);
    expect(headers(by("/webhook/dashboard-log")[0]!)["x-cliq-secret"]).toBe("test-contact");
    expect(body(by("/webhook/dashboard-log")[0]!)).toMatchObject({
      user_name: "María Santos", session_id: "sess-1", page: "/escalations", action_id: "diagnose_issue",
      kind: "read", args: '{"issue":"X"}', status: "OK", result_summary: "diagnose_issue: SYSTEM X",
    }); // prettier-ignore
    expect(insertRows).not.toHaveBeenCalled();
  });

  it("switch on n8n: n8n only", async () => {
    configured();
    await run();
    expect(by("/webhook/dashboard-log")).toHaveLength(1);
    expect(by("/v1/dashboard-log")).toHaveLength(0);
  });

  it("shadow: n8n as before, plus a dry run of the same line in the backend", async () => {
    configured();
    mode = "shadow";
    await run();
    expect(by("/webhook/dashboard-log")).toHaveLength(1);
    await vi.waitFor(() => expect(by("/v1/dashboard-log")).toHaveLength(1));
    expect(body(by("/v1/dashboard-log")[0]!)).toMatchObject({
      dry_run: true,
      action_id: "diagnose_issue",
    });
  });

  it("core: the backend stores it with the key and the user's name; n8n is not called", async () => {
    configured();
    mode = "core";
    await run();
    expect(by("/webhook/dashboard-log")).toHaveLength(0);
    const c = by("/v1/dashboard-log")[0]!;
    expect(headers(c)["X-API-Key"]).toBe("core-key");
    expect(decodeURIComponent(headers(c)["X-Acting-User"]!)).toBe("María Santos");
    expect(body(c)).toMatchObject({
      user_name: "María Santos",
      action_id: "diagnose_issue",
      status: "OK",
    });
    expect(body(c)).not.toHaveProperty("dry_run");
    expect(insertRows).not.toHaveBeenCalled();
  });

  it("backend unreachable, 409 or 503: n8n takes over (nothing is lost)", async () => {
    configured();
    mode = "core";
    for (const fail of [
      () => {
        throw new Error("connect ECONNREFUSED");
      },
      () => Response.json({}, { status: 409 }),
      () => Response.json({}, { status: 503 }),
    ]) {
      // prettier-ignore
      calls = [];
      coreLog = fail;
      await run();
      expect(by("/webhook/dashboard-log")).toHaveLength(1);
    }
    expect(insertRows).not.toHaveBeenCalled();
  });

  it("a line stored in the backend but not copied to n8n is not logged a second time", async () => {
    configured();
    mode = "core";
    coreLog = () => Response.json({ detail: { saved_in_backend: true } }, { status: 502 });
    await run();
    expect(by("/webhook/dashboard-log")).toHaveLength(0);
    expect(insertRows).not.toHaveBeenCalled();
  });

  it("any other backend failure falls to the last resort, the direct insert; logging never throws", async () => {
    configured();
    mode = "core";
    coreLog = () => Response.json({}, { status: 500 });
    await expect(run()).resolves.toBeUndefined();
    expect(insertRows).toHaveBeenCalledTimes(1);
  });

  it("when the n8n workflow fails, the direct insert still keeps the line, as before", async () => {
    n8nOk = false;
    await expect(run()).resolves.toBeUndefined();
    expect(insertRows).toHaveBeenCalledTimes(1);
  });

  it("the line is cut to the same lengths as before (user 80, arguments 2000, summary 500)", async () => {
    await audit(
      { ...CTX, userName: "u".repeat(120) },
      "x",
      "read",
      { big: "a".repeat(5000) },
      "OK",
      "s".repeat(900),
    );
    const sent = body(by("/webhook/dashboard-log")[0]!);
    expect([sent.user_name.length, sent.args.length, sent.result_summary.length]).toEqual([
      80, 2000, 500,
    ]);
  });
});

describe("Browser error reports use the same engine", () => {
  it("on core a browser error is stored in the backend as (browser), kind ui, status ERROR", async () => {
    configured();
    mode = "core";
    const mod = (await import("../src/routes/api/assistant.client-error.ts")).Route as unknown as {
      options: {
        server: { handlers: Record<string, (c: { request: Request }) => Promise<Response>> };
      };
    };
    const r = await mod.options.server.handlers["POST"]!({
      request: new Request("https://dash.example/", {
        method: "POST",
        body: JSON.stringify({
          page: "/clients",
          where: "render",
          name: "TypeError",
          message: "boom",
          stack: "at x",
        }),
        headers: { "content-type": "application/json" },
      }),
    });
    expect(await r.json()).toEqual({ ok: true });
    const c = by("/v1/dashboard-log")[0]!;
    expect(decodeURIComponent(headers(c)["X-Acting-User"]!)).toBe("(browser)");
    expect(body(c)).toMatchObject({
      user_name: "(browser)",
      action_id: "client_error",
      kind: "ui",
      status: "ERROR",
      page: "/clients",
      result_summary: "TypeError: boom",
    });
    expect(by("/webhook/")).toHaveLength(0);
  });
});
