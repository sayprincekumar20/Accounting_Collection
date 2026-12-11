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

const CLIENTS = "rJpqXxmxhqJnlLrJ";
const QUEUE = "LixqhIFzsJKk3dll";
const ID = "ZOHO FORM TEST ACCOUNT___pk@x.co";
const activeClient = (extra: Record<string, unknown> = {}) => ({
  client_id: ID, client_name: "ZOHO FORM TEST ACCOUNT", status: "ACTIVE", phone: "639170000000", email: "pk@x.co", sales_team: true, ...extra,
}); // prettier-ignore

describe("client_statement", () => {
  it("names the statement the client last received, how and when, with a preview link", async () => {
    tables[CLIENTS] = [activeClient()];
    answers["/v1/statements/received"] = {
      items: [{ id: 41, client_id: ID, version: 3, total: 311.12, invoice_numbers: ["A", "B"], channel: "viber", sent_at: "2026-12-10T02:00:00Z" }],
    }; // prettier-ignore
    const d = await data("client_statement", { client: "zoho form test" });
    expect(d).toMatchObject({
      client: "ZOHO FORM TEST ACCOUNT", received: true, version: 3, channel: "viber",
      sent_at: "2026-12-10T02:00:00Z", invoices: 2, preview_url: "/api/statements?file=41",
    }); // prettier-ignore
  });
  it("says plainly when no statement was received yet", async () => {
    tables[CLIENTS] = [activeClient()];
    answers["/v1/statements/received"] = { items: [] };
    expect(await data("client_statement", { client: "ZOHO FORM TEST ACCOUNT" })).toMatchObject({
      received: false,
    });
  });
});

describe("why_not_contacted", () => {
  const row = (kind: string, status: string, extra: Record<string, unknown> = {}) => ({
    client_id: ID, kind, queue_status: status, reason: "", planned_day: "", sent_date: "", ...extra,
  }); // prettier-ignore
  beforeEach(() => {
    answers["/v1/engine/status"] = { blocked: false, blocked_by: [] };
  });
  it("paused by an open promise", async () => {
    tables[CLIENTS] = [activeClient()];
    tables[QUEUE] = [
      row("TEXT", "SUPPRESSED", { reason: "an open payment promise pauses reminders" }),
      row("CALL", "SUPPRESSED", { reason: "an open payment promise pauses reminders" }),
    ];
    const d = await data("why_not_contacted", { client: "ZOHO FORM TEST" });
    expect(d["text"]).toMatchObject({ status: "SUPPRESSED" });
    expect(String((d["text"] as { why: string }).why)).toMatch(/paused/i);
    expect(String((d["text"] as { why: string }).why)).toMatch(/promise/);
  });
  it("not approved this week", async () => {
    tables[CLIENTS] = [activeClient()];
    tables[QUEUE] = [row("TEXT", "WAITING_APPROVAL"), row("CALL", "WAITING_APPROVAL")];
    const d = await data("why_not_contacted", { client: ID });
    expect(String((d["text"] as { why: string }).why)).toMatch(/not approved/i);
  });
  it("waits for its planned day, and says sending is locked when it is", async () => {
    answers["/v1/engine/status"] = { blocked: true, blocked_by: ["OUTBOUND_LOCKED"] };
    tables[CLIENTS] = [activeClient()];
    tables[QUEUE] = [row("TEXT", "WAITING_SCHEDULE", { planned_day: "2026-12-11", reason_code: "NOT_COLLECTION_DAY" })];
    const d = await data("why_not_contacted", { client: ID });
    expect(String((d["text"] as { why: string }).why)).toMatch(/2026-12-11/);
    expect(d["sending_locked"]).toBe(true);
    expect(d["call"]).toMatchObject({ status: "", why: expect.stringMatching(/no call/i) });
  }); // prettier-ignore
  it("never contacted: an internal account", async () => {
    tables[CLIENTS] = [activeClient({ internal_account: true })];
    const d = await data("why_not_contacted", { client: ID });
    expect(String(d["answer"])).toMatch(/internal/i);
  });
  it("no phone and no email is said too", async () => {
    tables[CLIENTS] = [activeClient({ phone: "", email: "" })];
    tables[QUEUE] = [row("TEXT", "SKIPPED", { reason: "no mobile number or email" })];
    const d = await data("why_not_contacted", { client: ID });
    expect(d["contact"]).toMatchObject({ phone: false, email: false });
  });
});

describe("reply_drafts", () => {
  beforeEach(() => {
    tables[CLIENTS] = [activeClient()];
    answers["/v1/agent/drafts"] = {
      drafts: [{ id: 7, client_id: ID, channel: "sms", status: "draft", inbound_text: "I paid already", reply_text: "Thank you, we will check.", summary: "paid claim", guard_notes: "", created_at: "2026-12-10T03:00:00Z" }],
    }; // prettier-ignore
  });
  it("lists the replies waiting for AR review", async () => {
    const d = await data("reply_drafts", {});
    expect(calls.some((u) => u.includes("/v1/agent/drafts?status=draft"))).toBe(true);
    expect(d["waiting"]).toBe(1);
    expect((d["drafts"] as unknown[])[0]).toMatchObject({ id: 7, client: "ZOHO FORM TEST ACCOUNT", channel: "SMS" });
  }); // prettier-ignore
  it("opening one shows it in full and opens that client's conversation page", async () => {
    const r = await runAction("reply_drafts", { id: 7 }, ctx);
    expect(r.result?.data).toMatchObject({ id: 7, client_message: "I paid already", draft_reply: "Thank you, we will check." });
    expect(r.result?.ui).toEqual({ op: "navigate", to: "/sms", search: { q: "ZOHO FORM TEST ACCOUNT" } });
  }); // prettier-ignore
});

describe("download_report", () => {
  it("asks the dashboard to download the weekly Excel for that week", async () => {
    const r = await runAction("download_report", { period: "weekly", date: "2026-12-10" }, ctx);
    expect(r.result?.ui).toEqual({ op: "download_report", kind: "weekly", date: "2026-12-10" });
  });
});
