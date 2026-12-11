// The assistant on the reminder engine (wave4.reminders = core): live engine facts, the week's contact plan,
// daily and weekly reports, and no tools that went through the retired n8n flows.
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

const tables: Record<string, Record<string, unknown>[]> = {};
vi.mock("../src/lib/n8n-datatable", () => ({
  RECENT_60_DAYS: { sinceDays: 60, dateColumn: "timestamp" },
  fetchAllDataTableRows: async (id: string) => tables[id] ?? [],
  fetchDataTable: async (id: string) => ({ rows: tables[id] ?? [], truncated: false }),
  insertDataTableRows: async () => undefined,
  clearDataTableCache: () => {},
  truncationHeaders: () => ({}),
}));
const { runAction, toolDefinitions } = await import("../src/lib/assistant/registry");
await import("../src/lib/assistant/tools");
const { clearSwitchCache } = await import("../src/lib/core-client");

const CORE = "https://core.example";
const ctx = { userName: "Tester", sessionId: "s1", page: "/", workingSet: [] as string[] };
let mode = "core";
let calls: string[] = [];
const answers: Record<string, unknown> = {};

beforeEach(() => {
  for (const k of Object.keys(tables)) delete tables[k];
  for (const k of Object.keys(answers)) delete answers[k];
  mode = "core";
  calls = [];
  process.env["CORE_URL"] = CORE;
  process.env["CORE_API_KEY"] = "core-key";
  clearSwitchCache();
  vi.stubGlobal(
    "fetch",
    vi.fn(async (url: string) => {
      const u = String(url);
      calls.push(u);
      if (u === `${CORE}/v1/switches`)
        return Response.json({
          items: ["wave4.reminders", "wave1.logs", "wave1.approvals"].map((key) => ({ key, mode })),
        });
      const path = u.slice(CORE.length).split("?")[0]!;
      if (path in answers) return Response.json(answers[path]);
      return Response.json({ ok: true });
    }),
  );
});
afterEach(() => {
  vi.unstubAllGlobals();
  delete process.env["CORE_URL"];
  delete process.env["CORE_API_KEY"];
  clearSwitchCache();
});

const data = async (id: string, args: Record<string, unknown> = {}) => {
  const r = await runAction(id, args, ctx);
  if (!r.ok) throw new Error(r.error);
  return r.result!.data as Record<string, unknown>;
};

describe("workflow_health on the engine", () => {
  it("reports the outbound lock, the scheduler and the engine's open alerts, not n8n's old health table", async () => {
    tables["vu4Ar3YK7tj0VaKy"] = [{ status: "open", title: "OLD n8n problem", severity: "urgent" }];
    answers["/v1/engine/status"] = {
      outbound_enabled: false, blocked: true, blocked_by: ["OUTBOUND_LOCKED"],
      scheduler: { enabled: true, last_runs: { queue_build: "2026-12-11T01:00:00Z", close_out: null } },
    }; // prettier-ignore
    answers["/v1/engine/alerts"] = {
      items: [{ severity: "warning", title: "SMS phone offline", detail: "x", affected: "texts", suggested_fix: "restart", last_seen: "2026-12-11T01:00:00Z", occurrences: 2 }],
    }; // prettier-ignore
    const d = await data("workflow_health");
    expect(d["sending"]).toMatchObject({ locked: true, reasons: ["OUTBOUND_LOCKED"] });
    expect(d["open_problems"]).toBe(1);
    expect(JSON.stringify(d)).toContain("SMS phone offline");
    expect(JSON.stringify(d)).not.toContain("OLD n8n problem");
  });
});

describe("contact_plan", () => {
  it("gives each day's clients with their text and call status, and who has no day left", async () => {
    answers["/v1/engine/plan"] = {
      week_start: "2026-12-07",
      days: [
        { date: "2026-12-07", texts: 0, calls: 0, clients: [] },
        { date: "2026-12-11", texts: 1, calls: 1, clients: [{ client: "ZOHO FORM TEST ACCOUNT", planned_by: "default", text: "PENDING", call: "WAITING_SCHEDULE" }] },
      ],
      no_day_left: [{ client: "Late Co", group_key: "L" }],
    }; // prettier-ignore
    const d = await data("contact_plan", { day: "2026-12-11" });
    expect(d["week_start"]).toBe("2026-12-07");
    expect(d["days"]).toEqual([
      { date: "2026-12-11", clients: [{ client: "ZOHO FORM TEST ACCOUNT", why: "Wednesday to Friday (no preferred day ahead)", text: "PENDING", call: "WAITING_SCHEDULE" }] },
    ]); // prettier-ignore
    expect(d["no_day_left"]).toEqual(["Late Co"]);
  });
});

describe("period_report", () => {
  it("daily: asks the backend for that day and returns its summary", async () => {
    answers["/v1/reports/daily"] = {
      date: "2026-12-10",
      summary: { approvals: { clients: 2 }, texts: { sent: 3 }, calls: { placed: 1 }, collected: 500 },
      clients: [{ client: "A" }, { client: "B" }],
    }; // prettier-ignore
    const d = await data("period_report", { period: "daily", date: "2026-12-10" });
    expect(calls.some((u) => u.endsWith("/v1/reports/daily?date=2026-12-10"))).toBe(true);
    expect(d).toMatchObject({ period: "daily", date: "2026-12-10", clients: 2 });
    expect(d["summary"]).toMatchObject({ texts: { sent: 3 } });
  });
  it("weekly: Monday to Sunday with the previous week for comparison", async () => {
    answers["/v1/reports/weekly"] = {
      week_start: "2026-12-07", week_end: "2026-12-13",
      summary: { texts: { sent: 9 } }, previous: { texts: { sent: 4 } }, clients: [], days: [],
    }; // prettier-ignore
    const d = await data("period_report", { period: "weekly", date: "2026-12-10" });
    expect(calls.some((u) => u.endsWith("/v1/reports/weekly?week=2026-12-10"))).toBe(true);
    expect(d).toMatchObject({ week_start: "2026-12-07", week_end: "2026-12-13" });
    expect(d["previous_week"]).toMatchObject({ texts: { sent: 4 } });
  });
});

describe("queue_status", () => {
  it("counts clients once, with texts and calls apart", async () => {
    tables["rJpqXxmxhqJnlLrJ"] = [{ client_id: "A", client_name: "A", status: "ACTIVE" }];
    tables["LixqhIFzsJKk3dll"] = [
      { client_id: "A", kind: "TEXT", queue_status: "PENDING", collection_amount: 100 },
      { client_id: "A", kind: "CALL", queue_status: "PENDING", collection_amount: 100 },
    ];
    const d = await data("queue_status");
    expect(d["PENDING"]).toEqual({ clients: 1, texts: 1, calls: 1, amount: "PHP 100.00" });
  });
});

describe("tools that went through the retired n8n flows", () => {
  const RETIRED = ["contact_clients", "prepare_reminder", "reports"];
  it("are not offered to the model on the engine, and refuse to run", async () => {
    const names = (await toolDefinitions()).map((t) => t.function.name);
    for (const id of RETIRED) expect(names).not.toContain(id);
    expect(names).toEqual(
      expect.arrayContaining(["contact_plan", "period_report", "workflow_health"]),
    );
    const r = await runAction("contact_clients", { clients: ["A"] }, ctx, true);
    expect(r.ok).toBe(false);
    expect(r.error).toMatch(/reminder engine/);
  });
  it("run_recovery offers only call_again on the engine", async () => {
    const tool = (await toolDefinitions()).find((t) => t.function.name === "run_recovery")!;
    const action = (tool.function.parameters as { properties: { action: { enum: string[] } } }).properties.action;
    expect(action.enum).toEqual(["call_again"]);
  }); // prettier-ignore
  it("on n8n the old tools stay and the engine-only ones are hidden", async () => {
    mode = "n8n";
    clearSwitchCache();
    const names = (await toolDefinitions()).map((t) => t.function.name);
    expect(names).toEqual(expect.arrayContaining(RETIRED));
    expect(names).not.toContain("contact_plan");
  });
});
