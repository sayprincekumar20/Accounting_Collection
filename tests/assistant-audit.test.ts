// Findings of the assistant audit (22 Dec 2026), each pinned by a test.
process.env.CORE_URL = "https://core.example";
process.env.CORE_API_KEY = "core-key";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

const tables: Record<string, Record<string, unknown>[]> = {};
const failing = new Set<string>();
vi.mock("../src/lib/tables", () => ({
  RECENT_60_DAYS: { sinceDays: 60, dateColumn: "timestamp" },
  fetchAllDataTableRows: async (id: string) => {
    if (failing.has(id)) throw new Error("backend /v1/clients/rows answered 500");
    return tables[id] ?? [];
  },
  fetchDataTable: async (id: string) => ({ rows: tables[id] ?? [], truncated: false }),
  clearDataTableCache: () => {},
  truncationHeaders: () => ({}),
}));
const { runAction } = await import("../src/lib/assistant/registry");
await import("../src/lib/assistant/tools");
const { recoveryNote } = await import("../src/lib/assistant/issue-tools");

const CLIENTS = "rJpqXxmxhqJnlLrJ";
const QUEUE = "LixqhIFzsJKk3dll";
const ctx = (ws: string[] = []) => ({
  userName: "Tester",
  sessionId: "s1",
  page: "/",
  workingSet: ws,
});
const client = (id: string, extra: Record<string, unknown> = {}) => ({
  client_id: id,
  client_name: id.split("___")[0],
  status: "ACTIVE",
  overdue_total: 1000,
  current_total: 0,
  collection_amount: 1000,
  phone: "639171234567",
  email: "a@b.co",
  sales_team: true,
  branches_data: "[]",
  ...extra,
});
// The engine files a client's queue rows under payer + mobile; the Clients list uses parent + email.
const queueRow = (status: string, kind = "TEXT") => ({
  client_id: "ACME FOODS___639171234567",
  old_client_id: "ACME FOODS___a@b.co",
  queue_status: status,
  kind,
  collection_amount: 1000,
});

beforeEach(() => {
  for (const k of Object.keys(tables)) delete tables[k];
  failing.clear();
  vi.stubGlobal(
    "fetch",
    vi.fn(async () => new Response(JSON.stringify({ ok: true, saved: 1 }), { status: 200 })),
  );
});
afterEach(() => vi.unstubAllGlobals());

describe("queue rows are found under the Clients-list id", () => {
  beforeEach(() => {
    tables[CLIENTS] = [client("ACME FOODS___a@b.co")];
    tables[QUEUE] = [queueRow("SENT"), queueRow("WAITING_APPROVAL", "CALL")];
  });
  it("get_client shows the client's queue status", async () => {
    const r = await runAction("get_client", { client: "Acme Foods" }, ctx());
    expect(JSON.stringify(r.result?.data)).toMatch(/"queue_status":"(SENT|WAITING_APPROVAL)"/);
  });
  it("queue_status counts the rows under their real status, not STALE", async () => {
    const by = (await runAction("queue_status", {}, ctx())).result?.data as Record<string, unknown>;
    expect(Object.keys(by).sort()).toEqual(["SENT", "WAITING_APPROVAL"]);
  });
  it("why_not_contacted finds this week's text and call", async () => {
    const d = (await runAction("why_not_contacted", { client: "Acme Foods" }, ctx())).result
      ?.data as { text: { status: string }; call: { status: string } };
    expect(d.text.status).toBe("SENT");
    expect(d.call.status).toBe("WAITING_APPROVAL");
  });
});

describe("a data source that fails is an error, never an empty answer", () => {
  it("find_clients fails instead of saying 0 clients matched", async () => {
    failing.add(CLIENTS);
    const r = await runAction("find_clients", {}, ctx());
    expect(r.ok).toBe(false);
    expect(r.error).toMatch(/answered 500/);
  });
});

describe("the confirmation shows exactly what will change, and runs exactly that", () => {
  beforeEach(() => {
    tables[CLIENTS] = [
      client("Siargao Inn___s@x.co"),
      client("Inner Circle Cafe___i@x.co"),
      client("Other Co___o@x.co", { sales_team: false }),
    ];
  });
  it("names the clients the server matched, not only what the model typed", async () => {
    const r = await runAction(
      "approve_clients",
      { clients: ["Inn", "Other Co", "Nobody"], approve: true },
      ctx(),
    );
    const p = r.needsConfirmation!;
    expect(p.preview).toContain("Approve 1 client: Siargao Inn");
    expect(p.preview).toContain("Owner not in the Sales Team, not approved: Other Co");
    expect(p.preview).toContain("Not found: Nobody");
  });
  it("a working set is frozen into client ids when the confirmation is asked", async () => {
    const r = await runAction(
      "approve_clients",
      { use_working_set: true, approve: true },
      ctx(["Siargao Inn___s@x.co", "Inner Circle Cafe___i@x.co"]),
    );
    const args = r.needsConfirmation!.args as { clients: string[]; use_working_set?: boolean };
    expect(args.clients).toEqual(["Siargao Inn___s@x.co", "Inner Circle Cafe___i@x.co"]);
    expect(args.use_working_set).toBeUndefined();
    // Confirmed later, after the working set changed: the frozen list is what gets approved.
    const done = await runAction("approve_clients", args, ctx(["Other Co___o@x.co"]), true);
    expect((done.result?.data as { clients: string[] }).clients).toEqual([
      "Siargao Inn",
      "Inner Circle Cafe",
    ]);
  });
});

describe("promises the backend does not send", () => {
  it("has_active_promise says the dates are not available instead of answering 0", async () => {
    tables[CLIENTS] = [client("Acme___a@b.co")];
    const d = (await runAction("find_clients", { has_active_promise: true }, ctx())).result
      ?.data as { note?: string };
    expect(d.note).toMatch(/promise dates are not available/i);
  });
});

describe("recovery note", () => {
  it("only names actions the assistant really has", async () => {
    const note = await recoveryNote();
    expect(note).toContain("run_recovery");
    expect(note).not.toContain("prepare_reminder");
  });
});
