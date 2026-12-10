import { beforeEach, describe, expect, it, vi } from "vitest";
import { parseBatch, clientOutcome, type Batch } from "../src/lib/batch-report";

const posts: { path: string; body: unknown }[] = [];
const A = "ACME FOODS___acct@acme.ph";

const client = {
  client_id: A,
  client_name: "ACME FOODS",
  status: "ACTIVE",
  email: "acct@acme.ph",
  branches_data: JSON.stringify([
    {
      branch_name: "ACME FOODS",
      invoice_details: JSON.stringify([
        {
          invoice_number: "INV-1",
          balance: 100,
          amount: 100,
          status: "OVERDUE",
          due_date: "2026-11-01",
        },
        {
          invoice_number: "INV-2",
          balance: 50,
          amount: 50,
          status: "OVERDUE",
          due_date: "2026-11-02",
        },
      ]),
    },
  ]),
};
const batch = (at: string, invoices: [string, number, string][]) =>
  parseBatch({
    batch_id: at,
    approved_at: at,
    approved_by: "Ana",
    source: "dashboard",
    balance_at_approval: 150,
    overdue_at_approval: 150,
    clients_json: JSON.stringify([
      { client_id: A, client_name: "ACME FOODS", balance: 150, invoices },
    ]),
    note: "",
  })!;
// newest first: one approval AFTER the week (ignored), the latest before it (INV-2 only), an older one (INV-1 only)
const after = batch("2026-12-15T01:00:00Z", [
  ["INV-1", 100, "O"],
  ["INV-2", 50, "O"],
]);
const latest = batch("2026-12-08T01:00:00Z", [["INV-2", 50, "O"]]);
const older = batch("2026-12-01T01:00:00Z", [["INV-1", 100, "O"]]);

vi.mock("../src/lib/core-client", () => ({
  coreFetch: vi.fn(async (path: string, init: { body?: unknown }) => {
    if (path.startsWith("/v1/reports/weekly/remarks")) {
      posts.push({ path, body: init.body });
      return Response.json({ saved: 1 });
    }
    const empty = {
      approvals: { batches: 0, clients: 0, invoices: 0, amount: 0 },
      texts: { sent: 0, failed: 0, fallback: 0, delivered: 0, by_channel: {} },
      calls: { placed: 0, picked_up: 0, not_reached: 0 },
      replies: { total: 0, by_channel: {} },
      promises: 0,
      escalations: { opened: 0, resolved: 0 },
      collected: { amount: 0, invoices: 0 },
    };
    return Response.json({
      week_start: "2026-12-07",
      week_end: "2026-12-13",
      start: "2026-12-06T16:00:00+00:00",
      end: "2026-12-13T16:00:00+00:00",
      summary: empty,
      previous: empty,
      days: [],
      actions: [],
      clients: [
        {
          key: "acme foods",
          client: "ACME FOODS",
          approved: false,
          texts_sent: 1,
          texts_failed: 0,
          fallback: false,
          calls: 0,
          picked_up: false,
          not_reached: false,
          replies: 0,
          promise_date: "",
          escalated: false,
          collected: 0,
          test_account: false,
        },
      ],
    });
  }),
}));
vi.mock("../src/lib/n8n-datatable", () => ({ fetchAllDataTableRows: vi.fn(async () => []) }));
vi.mock("../src/lib/batch-report-server", () => ({
  computeBatches: vi.fn(async () => {
    const all: Batch[] = [after, latest, older];
    return {
      results: all.map((b) => ({
        batch: b,
        label: b.batch_id,
        outcomes: b.clients.map((bc) =>
          clientOutcome({
            batch: b,
            bc,
            batches: all,
            client,
            logs: [],
            conversations: [],
            promises: [],
            escalations: [],
            calls: new Map(),
          }),
        ),
        summary: {},
      })),
      clients: new Map([[A, client]]),
    };
  }),
}));

beforeEach(() => {
  posts.length = 0;
});

describe("weekly Excel: AR invoices sheet", () => {
  it("a week that is already over is not given today's remarks", async () => {
    vi.setSystemTime(new Date("2026-12-20T03:00:00Z")); // the week of Dec 7-13 is over
    const { periodWorkbook } = await import("../src/lib/period-report-server");
    await periodWorkbook("weekly", "2026-12-10");
    expect(posts).toHaveLength(0);
    vi.useRealTimers();
  });

  it("uses each client's latest approval before the week ended, and keeps this week's remarks", async () => {
    vi.setSystemTime(new Date("2026-12-10T03:00:00Z")); // during the week

    const { periodWorkbook } = await import("../src/lib/period-report-server");
    const wb = await periodWorkbook("weekly", "2026-12-10");
    expect(wb.file_name).toBe("Weekly report - 2026-12-07 to 2026-12-13.xlsx");
    expect(wb.sheets.map((s) => s.name)).toEqual([
      "Summary",
      "Day by day",
      "Clients",
      "AR invoices",
      "Actions",
    ]);
    const ar = wb.sheets.find((s) => s.name === "AR invoices")!.rows;
    expect(ar).toHaveLength(2); // header + INV-2 only
    expect(ar[1]![5]).toBe("INV-2");
    expect(ar[1]).toHaveLength(22);
    expect(posts).toHaveLength(1);
    expect(posts[0]!.path).toBe("/v1/reports/weekly/remarks?week=2026-12-07");
    expect(
      (posts[0]!.body as { rows: { invoice_number: string }[] }).rows.map((r) => r.invoice_number),
    ).toEqual(["INV-2"]);
  });
});
