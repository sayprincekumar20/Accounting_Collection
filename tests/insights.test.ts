import { describe, expect, it, vi } from "vitest";

const tables: Record<string, Record<string, unknown>[]> = {};
vi.mock("../src/lib/tables", () => ({
  RECENT_60_DAYS: { sinceDays: 60, dateColumn: "timestamp" },
  fetchAllDataTableRows: async (id: string) => tables[id] ?? [],
  fetchDataTable: async (id: string) => ({ rows: tables[id] ?? [], truncated: false }),
  insertDataTableRows: async () => {},
  clearDataTableCache: () => {},
  truncationHeaders: () => ({}),
}));
const { escalationType, escalationAgeHours } = await import("../src/lib/escalation-type");
const { computeInsights, bucketOf } = await import("../src/routes/api/insights");

describe("escalationType (English and Taglish reasons)", () => {
  it.each([
    ["Claims already paid", "Paid claim"],
    ["Nagbayad na po ng kalahati - partial payment", "Paid claim"],
    ["Dispute: says the balance is wrong", "Dispute"],
    ["Missing PO numbers", "Document request"],
    ["SOA request via email", "Document request"],
    ["Customer asked for a call back tomorrow", "Callback"],
    ["Wrong number - not our client", "Wrong contact"],
    ["New contact email for accounting", "Contact change"],
    ["Something else entirely", "Other"],
  ])("%s -> %s", (reason, type) => expect(escalationType(reason)).toBe(type));
  it("measures open time until done", () => {
    expect(escalationAgeHours("2026-11-01T00:00:00Z", "DONE", "2026-11-01T06:00:00Z")).toBe(6);
    expect(
      escalationAgeHours(
        "2026-11-01T00:00:00Z",
        "OPEN",
        "",
        new Date("2026-11-03T00:00:00Z").getTime(),
      ),
    ).toBe(48);
  });
});

describe("computeInsights (mock data)", () => {
  const now = new Date("2026-11-11T02:00:00Z").getTime(); // Wed 11 Nov, 10:00 Manila
  const inv = (no: string, due: string, bal: number, status = "OVERDUE") => ({
    invoice_number: no,
    due_date: due,
    balance: bal,
    status,
  });
  const client = (id: string, invoices: object[], extra: Record<string, unknown> = {}) => ({
    client_id: id,
    client_name: id.split("___")[0],
    status: "ACTIVE",
    collection_amount: (invoices as { balance: number }[]).reduce((t, i) => t + i.balance, 0),
    overdue_total: (invoices as { balance: number; status: string }[])
      .filter((i) => i.status === "OVERDUE")
      .reduce((t, i) => t + i.balance, 0),
    branches_data: JSON.stringify([
      { branch_name: "B1", invoice_details: JSON.stringify(invoices) },
    ]),
    ...extra,
  });
  const clients = [
    client("A Co___a", [inv("1", "2026-11-01", 1000), inv("2", "2026-07-01", 5000)]), // 10 days, 133 days
    client("B Co___b", [inv("3", "2026-09-20", 2000), inv("4", "2026-11-30", 300, "CURRENT")]), // 52 days, current
  ];
  const promises = [
    { client_id: "A Co___a", promise_date: "2026-11-13", timestamp: "2026-11-11T01:00:00Z" },
  ];
  const r = computeInsights(
    clients,
    promises,
    [
      {
        entry_id: "e1",
        client_id: "A Co___a",
        channel: "SMS",
        reason: "Claims already paid",
        status: "",
        timestamp: "2026-11-08T00:00:00Z",
      },
      { entry_id: "e2", client_id: "B Co___b", channel: "SYSTEM", reason: "system alert" },
    ],
    [{ company_key: "a co", approved: true, approved_at: "2026-11-11T01:00:00Z" }],
    [
      {
        client_id: "A Co___a",
        channel: "VIBER",
        event_type: "SEND_SUCCESS",
        timestamp: "2026-11-11T01:10:00Z",
      },
      {
        client_id: "A Co___a",
        channel: "VOICE",
        event_type: "CALL_INITIATED",
        timestamp: "2026-11-11T01:20:00Z",
      },
    ],
    [
      {
        client_id: "A Co___a",
        channel: "VOICE",
        message_text: "AI: Hello po\nUser: next week",
        timestamp: "2026-11-11T01:25:00Z",
      },
    ],
    now,
  );

  it("puts invoices in the right aging bucket and counts the promised part", () => {
    const by = Object.fromEntries(r.aging.map((a) => [a.bucket, a]));
    expect(by["1-30 days"]).toMatchObject({ amount: 1000, promised: 1000 });
    expect(by["31-60 days"]).toMatchObject({ amount: 2000, promised: 0 });
    expect(by["90+ days"]).toMatchObject({ amount: 5000, promised: 5000 });
    expect(by["Current"]).toMatchObject({ amount: 300, promised: 0 });
  });
  it("promise pipeline: this week", () => {
    expect(r.pipeline.this_week).toEqual({ clients: 1, amount: 6000 });
  });
  it("a cancelled promise is not a promise: no pipeline, no promised share, no funnel step (Prince, 15 Dec)", () => {
    const cancelled = [
      { client_id: "A Co___a", promise_date: "2026-11-13", status: "open", timestamp: "2026-11-10T01:00:00Z" },
      { client_id: "B Co___b", promise_date: "2026-11-18", status: "cancelled", timestamp: "2026-11-11T01:00:00Z" },
      { client_id: "A Co___a", promise_date: "2026-11-20", status: "cancelled", timestamp: "2026-11-11T01:30:00Z" },
    ]; // prettier-ignore
    const x = computeInsights(clients, cancelled, [], [], [], [], now);
    // A's newest promise was cancelled, so its earlier open one (13 Nov) still stands; B has none.
    expect(x.pipeline.this_week).toEqual({ clients: 1, amount: 6000 });
    expect(x.pipeline.next_week).toEqual({ clients: 0, amount: 0 });
    const by = Object.fromEntries(x.aging.map((a) => [a.bucket, a]));
    expect(by["31-60 days"]).toMatchObject({ promised: 0 });
  });
  it("kept and broken follow the backend's status when it has one", () => {
    const done = [
      { client_id: "A Co___a", promise_date: "2026-11-05", status: "kept", timestamp: "2026-11-01T01:00:00Z" },
      { client_id: "B Co___b", promise_date: "2026-11-06", status: "broken", timestamp: "2026-11-01T01:00:00Z" },
    ]; // prettier-ignore
    const x = computeInsights(clients, done, [], [], [], [], now);
    expect([x.pipeline.kept, x.pipeline.broken]).toEqual([1, 1]);
  });
  it("escalations by type exclude system rows", () => {
    expect(r.escalations.find((e) => e.type === "Paid claim")).toMatchObject({ open: 1 });
    expect(r.escalations.reduce((t, e) => t + e.open + e.in_progress + e.done, 0)).toBe(1);
  });
  it("contact funnel this cycle", () => {
    expect(r.funnel.map((f) => f.clients)).toEqual([1, 1, 0, 1, 1, 1]); // nobody replied in writing
  });
  it("top overdue sorted by overdue amount", () => {
    expect(r.top_overdue.map((c) => c.client_name)).toEqual(["A Co", "B Co"]);
    expect(r.top_overdue[0]).toMatchObject({ oldest_days: 133, promised: true });
  });
  it("bucketOf: due today or later is current", () => {
    expect(bucketOf("2026-11-11", "OVERDUE", "2026-11-11")).toBe("Current");
    expect(bucketOf("2026-11-10", "OVERDUE", "2026-11-11")).toBe("1-30 days");
  });
});

describe("GET /api/client-snapshot", () => {
  it("returns the client's context with counter dates, and 400 without client_id", async () => {
    tables["rJpqXxmxhqJnlLrJ"] = [
      {
        client_id: "Snap Co___s@x.co",
        client_name: "Snap Co",
        status: "ACTIVE",
        contact_person: "Ana",
        phone: "639170000000",
        email: "s@x.co",
        ar_owner: "VANESSA LHEE CORTEJOS",
        credit_terms: "30 days",
        credit_limit: 50000,
        collection_schedule: "Friday",
        overdue_total: 100,
        current_total: 0,
        collection_amount: 100,
        branches_data: JSON.stringify([
          {
            branch_name: "B1",
            invoice_details: JSON.stringify([
              {
                invoice_number: "9",
                due_date: "2026-10-01",
                balance: 100,
                status: "OVERDUE",
                counter_date: "2026-09-01",
              },
            ]),
          },
        ]),
      },
    ];
    const mod = await import("../src/routes/api/client-snapshot");
    const h = (
      mod.Route as unknown as {
        options: { server: { handlers: { GET: (c: { request: Request }) => Promise<Response> } } };
      }
    ).options.server.handlers;
    expect((await h.GET({ request: new Request("https://x/api/client-snapshot") })).status).toBe(
      400,
    );
    const body = await (
      await h.GET({
        request: new Request("https://x/api/client-snapshot?client_id=Snap%20Co___s%40x.co"),
      })
    ).json();
    expect(body).toMatchObject({
      found: true,
      ar_owner: "VANESSA LHEE CORTEJOS",
      credit_terms: "30 days",
      collection_schedule: "Friday",
      total: 100,
    });
    expect(body.invoices[0]).toMatchObject({ number: "9", counter: "2026-09-01" });
  });
});

describe("contact funnel: the approval week", () => {
  it("an approval made on the weekend before this Monday counts for this week", async () => {
    const { computeInsights } = await import("../src/routes/api/insights");
    const now = new Date("2026-12-09T04:00:00Z").getTime(); // Wednesday Dec 9, Manila
    const r = computeInsights(
      [],
      [],
      [],
      [{ company_key: "a co", approved: true, approved_at: "2026-12-05T03:00:00Z" }], // Saturday Dec 5
      [],
      [],
      now,
    );
    expect(r.funnel[0]).toMatchObject({ step: "Approved", clients: 1 });
  });
});

describe("contact funnel: more detail (Prince, 16 Dec)", () => {
  it("each step has its amount, its share of the approved clients and who is in it, and a Replied step", async () => {
    const { computeInsights } = await import("../src/routes/api/insights");
    const now = new Date("2026-12-16T04:00:00Z").getTime(); // Wednesday Dec 16, Manila
    const client = (id: string, amount: number) => ({
      client_id: id,
      client_name: id.split("___")[0],
      status: "ACTIVE",
      collection_amount: amount,
      branches_data: "[]",
    });
    const t = "2026-12-15T02:00:00Z";
    const r = computeInsights(
      [client("A Co___a", 1000), client("B Co___b", 3000)],
      [{ client_id: "A Co___a", promise_date: "2026-12-18", timestamp: t }],
      [],
      [
        { company_key: "a co", approved: true, approved_at: t },
        { company_key: "b co", approved: true, approved_at: t },
      ],
      [
        { client_id: "A Co___a", channel: "SMS", event_type: "SEND_SUCCESS", timestamp: t },
        { client_id: "B Co___b", channel: "VIBER", event_type: "SEND_SUCCESS", timestamp: t },
      ],
      [
        {
          client_id: "A Co___a",
          channel: "SMS",
          direction: "INBOUND",
          message_text: "ok",
          timestamp: t,
        },
      ],
      now,
    );
    expect(r.funnel.map((f) => f.step)).toEqual([
      "Approved",
      "Texted",
      "Replied",
      "Called",
      "Answered",
      "Promised",
    ]);
    const by = Object.fromEntries(r.funnel.map((f) => [f.step, f]));
    expect(by["Approved"]).toMatchObject({ clients: 2, amount: 4000, pct: 100 });
    expect(by["Replied"]).toMatchObject({ clients: 1, amount: 1000, pct: 50, names: ["A Co"] });
    expect(by["Called"]).toMatchObject({ clients: 0, amount: 0, pct: 0, names: [] });
    expect(by["Texted"]?.names).toEqual(["B Co", "A Co"]); // biggest balance first
  });
});

describe("contact funnel: weekly automation only, approved amounts (Prince, 16 Dec)", () => {
  it("leaves out manual texts and calls, counts an answer only for an automatic call, and uses the approved invoices' amount", async () => {
    const { computeInsights } = await import("../src/routes/api/insights");
    const now = new Date("2026-12-16T04:00:00Z").getTime();
    const t = "2026-12-15T02:00:00Z";
    const branches = (invs: [string, number][]) =>
      JSON.stringify([{ branch_name: "B", invoice_details: JSON.stringify(invs.map(([n, b]) => ({ invoice_number: n, balance: b, due_date: "2026-12-01", status: "OVERDUE" }))) }]); // prettier-ignore
    const clients = [
      { client_id: "A Co___a", client_name: "A Co", status: "ACTIVE", collection_amount: 1100, branches_data: branches([["1", 100], ["2", 1000]]) },
      { client_id: "B Co___b", client_name: "B Co", status: "ACTIVE", collection_amount: 500, branches_data: branches([["3", 500]]) },
    ]; // prettier-ignore
    const r = computeInsights(
      clients,
      [],
      [],
      [
        { company_key: "a co", approved: true, approved_at: t, excluded_invoices: '["2"]' },
        { company_key: "b co", approved: true, approved_at: t, excluded_invoices: [] },
      ],
      [
        {
          client_id: "A Co___a",
          channel: "VOICE",
          event_type: "CALL_INITIATED",
          trigger_source: "ENGINE",
          timestamp: t,
        },
        {
          client_id: "B Co___b",
          channel: "VOICE",
          event_type: "CALL_INITIATED",
          trigger_source: "MANUAL",
          timestamp: t,
        },
        {
          client_id: "B Co___b",
          channel: "SMS",
          event_type: "SEND_SUCCESS",
          trigger_source: "MANUAL",
          timestamp: t,
        },
      ],
      [
        {
          client_id: "A Co___a",
          channel: "VOICE",
          direction: "OUTBOUND",
          message_text: "AI: Hello",
          timestamp: t,
        },
        {
          client_id: "B Co___b",
          channel: "VOICE",
          direction: "OUTBOUND",
          message_text: "AI: Hello",
          timestamp: t,
        },
      ],
      now,
    );
    const by = Object.fromEntries(r.funnel.map((f) => [f.step, f]));
    expect(by["Approved"]).toMatchObject({ clients: 2, amount: 600 }); // A: only invoice 1 (100); B: 500
    expect(by["Texted"]).toMatchObject({ clients: 0 }); // B's SMS was a manual contact
    expect(by["Called"]).toMatchObject({ clients: 1, amount: 100, names: ["A Co"] });
    expect(by["Answered"]).toMatchObject({ clients: 1, names: ["A Co"] }); // B answered a manual call: not counted
  });
});

describe("the test account counts like any other client (Prince, 17 Dec)", () => {
  it("the ZOHO FORM TEST ACCOUNT shows in the funnel, the aging and the top overdue", async () => {
    const { computeInsights } = await import("../src/routes/api/insights");
    const now = new Date("2026-12-16T04:00:00Z").getTime();
    const t = "2026-12-15T02:00:00Z";
    const id = "ZOHO FORM TEST ACCOUNT___pk@x.com";
    const branches = JSON.stringify([{ branch_name: "B", invoice_details: JSON.stringify([{ invoice_number: "T1", balance: 116.44, due_date: "2026-12-09", status: "OVERDUE" }]) }]); // prettier-ignore
    const r = computeInsights(
      [{ client_id: id, client_name: "ZOHO FORM TEST ACCOUNT", status: "ACTIVE", collection_amount: 116.44, overdue_total: 116.44, branches_data: branches }],
      [{ client_id: id, promise_date: "2026-12-18", timestamp: t }],
      [],
      [{ company_key: "zoho form test account", approved: true, approved_at: t }],
      [{ client_id: id, channel: "SMS", event_type: "SEND_SUCCESS", timestamp: t }],
      [{ client_id: id, channel: "SMS", direction: "INBOUND", message_text: "hi", timestamp: t }],
      now,
    ); // prettier-ignore
    const by = Object.fromEntries(r.funnel.map((f) => [f.step, f.clients]));
    expect(by).toMatchObject({ Approved: 1, Texted: 1, Replied: 1 });
    expect(r.aging.reduce((s, a) => s + a.amount, 0)).toBeCloseTo(116.44);
    expect(r.top_overdue.map((c) => c.client_name)).toEqual(["ZOHO FORM TEST ACCOUNT"]);
  });
});

describe("escalations: time to resolve (Prince, 16 Dec)", () => {
  it("gives each type the average hours from raised to resolved, and an overall average", async () => {
    const { computeInsights } = await import("../src/routes/api/insights");
    const now = new Date("2026-12-16T04:00:00Z").getTime();
    const esc = (reason: string, raised: string, handled: string) => ({
      entry_id: raised, client_id: "A Co___a", channel: "SMS", reason, status: "DONE", timestamp: raised, handled_at: handled,
    }); // prettier-ignore
    const r = computeInsights(
      [],
      [],
      [
        esc("Claims already paid", "2026-12-10T00:00:00Z", "2026-12-10T10:00:00Z"), // 10 h
        esc("Claims already paid", "2026-12-11T00:00:00Z", "2026-12-11T20:00:00Z"), // 20 h
        esc("Dispute: balance is wrong", "2026-12-12T00:00:00Z", "2026-12-14T00:00:00Z"), // 48 h
      ],
      [],
      [],
      [],
      now,
    );
    expect(r.escalations.find((e) => e.type === "Paid claim")).toMatchObject({
      done: 2,
      avg_resolve_hours: 15,
    });
    expect(r.escalations.find((e) => e.type === "Dispute")).toMatchObject({
      done: 1,
      avg_resolve_hours: 48,
    });
    expect(r.avg_resolve_hours).toBe(26); // (10 + 20 + 48) / 3
  });
});
