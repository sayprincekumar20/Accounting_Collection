import { describe, expect, it } from "vitest";
import {
  aging,
  channelChips,
  creditUsed,
  detailLine,
  invoiceCount,
  clientSummary,
  matchReason,
  money,
  queueIndex,
  statusOptions,
  dayDate,
  reminderStatus,
  sortClients,
  type ListClient,
} from "../src/lib/client-list";

const TODAY = "2026-12-11";
const c = (over: Partial<ListClient>): ListClient => ({
  client_id: "A___1",
  client_name: "A",
  parent_name: "",
  contact_person: "",
  email: "",
  phone: "",
  collection_amount: 0,
  due_date: "",
  invoice_numbers: "",
  ...over,
});

describe("aging", () => {
  it("says it in words with the right bucket", () => {
    expect(aging("2026-12-10", TODAY)).toEqual({ days: 1, text: "1 day overdue", bucket: "1-30" });
    expect(aging("2026-10-01", TODAY)).toMatchObject({
      days: 71,
      bucket: "31-90",
      text: "71 days overdue",
    });
    expect(aging("2024-02-21", TODAY)).toMatchObject({ bucket: "90+" });
    expect(aging("2026-12-11", TODAY)).toEqual({ days: 0, text: "Due today", bucket: "current" });
    expect(aging("2026-12-25", TODAY)).toEqual({
      days: -14,
      text: "Due in 14 days",
      bucket: "current",
    });
    expect(aging("2026-12-12", TODAY).text).toBe("Due in 1 day");
    expect(aging("", TODAY)).toEqual({ days: 0, text: "No due date", bucket: "none" });
  });
});

describe("formatting", () => {
  it("money in pesos with the sign, dates on one line", () => {
    expect(money(2144317.76)).toBe("PHP 2,144,317.76");
    expect(money(0)).toBe("PHP 0.00");
    expect(dayDate("2026-12-25")).toBe("25 Dec 2026");
    expect(dayDate("")).toBe("—");
  });
});

describe("reminderStatus", () => {
  it("one plain word for where the client stands this week", () => {
    const k = (rows: { queue_status: string }[], extra: Partial<ListClient> = {}) =>
      reminderStatus(c(extra), rows, TODAY).label;
    expect(k([])).toBe("Not in this week's queue");
    expect(k([{ queue_status: "WAITING_APPROVAL" }, { queue_status: "WAITING_APPROVAL" }])).toBe(
      "Pending approval",
    );
    expect(k([{ queue_status: "PENDING" }])).toBe("Scheduled to send");
    expect(k([{ queue_status: "SENT" }, { queue_status: "CALL_NOT_REACHED" }])).toBe(
      "Call not reached",
    );
    expect(k([{ queue_status: "SENT" }, { queue_status: "CALL_CONNECTED" }])).toBe("Reminder sent");
    expect(k([{ queue_status: "FAILED" }, { queue_status: "SENT" }])).toBe("Failed to send");
    expect(k([{ queue_status: "SKIPPED" }])).toBe("Not contacted (by rule)");
    expect(k([{ queue_status: "SENT" }], { ar_handoff_until: "2026-12-14" })).toBe(
      "Escalated to AR",
    );
    expect(k([{ queue_status: "SUPPRESSED" }], { promise_suppressed_until: "2026-12-20" })).toBe(
      "On hold: promised to pay",
    );
  });
});

describe("reminderStatus hint", () => {
  const hint = (rows: { queue_status: string; reason?: string }[]) =>
    reminderStatus(c({}), rows, TODAY).hint;
  it("explains each status in a sentence a non-technical person can read", () => {
    expect(hint([{ queue_status: "WAITING_APPROVAL" }])).toMatch(/not approved/i);
    expect(hint([])).toMatch(/no reminder is planned/i);
  });
  it("tells why a client is never contacted, in the engine's own words", () => {
    expect(
      hint([
        { queue_status: "SKIPPED", reason: "6 branches: statement PDF only, never contacted" },
      ]),
    ).toBe("6 branches: statement PDF only, never contacted");
  });
});

describe("balance and client details", () => {
  it("counts the open invoices", () => {
    expect(invoiceCount(c({ invoice_numbers: "29092, 30001,30002" }))).toBe(3);
    expect(invoiceCount(c({ invoice_numbers: "" }))).toBe(0);
  });
  it("says how much of the credit limit is used, only when there is a limit", () => {
    expect(creditUsed(c({ collection_amount: 250, credit_limit: 1000 }))).toEqual({
      limit: 1000,
      pct: 25,
    });
    expect(creditUsed(c({ collection_amount: 1500, credit_limit: 1000 }))?.pct).toBe(150);
    expect(creditUsed(c({ collection_amount: 250, credit_limit: null }))).toBeNull();
    expect(creditUsed(c({ collection_amount: 250, credit_limit: 0 }))).toBeNull();
  });
  it("one line with the terms, the salesperson and the AR owner, leaving out what is empty", () => {
    expect(detailLine(c({ credit_terms: "Net 30", sales_person: "Maria", ar_owner: "Ana" }))).toBe(
      "Terms: Net 30 · Sales: Maria · AR: Ana",
    );
    expect(detailLine(c({ sales_person: "Maria" }))).toBe("Sales: Maria");
    expect(detailLine(c({}))).toBe("");
  });
  it("sorts by the overdue amount", () => {
    const l = [
      c({ client_id: "a", overdue_total: 5 }),
      c({ client_id: "b", overdue_total: 50 }),
      c({ client_id: "d" }),
    ];
    expect(sortClients(l, "overdue", "desc").map((x) => x.client_id)).toEqual(["b", "a", "d"]);
  });
});

describe("sortClients", () => {
  const list = [
    c({ client_id: "a", client_name: "Bravo", collection_amount: 100, due_date: "2026-12-25" }),
    c({ client_id: "b", client_name: "alpha", collection_amount: 5000, due_date: "2026-11-01" }),
    c({ client_id: "c", client_name: "Charlie", collection_amount: 9000, due_date: "2026-11-01" }),
  ];
  it("defaults to most days overdue, then the biggest amount", () => {
    expect(sortClients(list, "aging", "desc").map((x) => x.client_id)).toEqual(["c", "b", "a"]);
  });
  it("sorts by amount, name and back", () => {
    expect(sortClients(list, "amount", "desc").map((x) => x.client_id)).toEqual(["c", "b", "a"]);
    expect(sortClients(list, "amount", "asc").map((x) => x.client_id)).toEqual(["a", "b", "c"]);
    expect(sortClients(list, "client", "asc").map((x) => x.client_name)).toEqual([
      "alpha",
      "Bravo",
      "Charlie",
    ]);
  });
});

describe("clientSummary", () => {
  it("totals for what is shown", () => {
    const s = clientSummary(
      [
        c({
          client_id: "a",
          overdue_total: 100,
          collection_amount: 130,
          due_date: "2026-01-01",
          phone: "09171234567",
        }),
        c({ client_id: "b", overdue_total: 50, due_date: "2026-12-01", email: "x@y.co" }),
        c({ client_id: "d", overdue_total: 0, due_date: "2026-12-30" }),
      ],
      new Map([["a", [{ queue_status: "WAITING_APPROVAL" }]]]),
      TODAY,
    );
    expect(s).toEqual({
      overdue: 150,
      over90: { amount: 100, count: 1 },
      noContact: 1,
      awaiting: 1,
      overdueClients: 2,
      outstanding: 130,
    });
  });
});

describe("queueIndex", () => {
  it("finds a queue row under the Clients list id, even though the queue groups by mobile", () => {
    const idx = queueIndex([
      { client_id: "ACME___639171234567", old_client_id: "ACME___a@b.co", queue_status: "SENT" },
      { client_id: "ZED___z@z.co", old_client_id: "", queue_status: "PENDING" },
      { client_id: "SAME___x", old_client_id: "SAME___x", queue_status: "FAILED" },
    ]);
    expect(idx.get("ACME___a@b.co")).toHaveLength(1);
    expect(idx.get("ACME___639171234567")).toHaveLength(1);
    expect(idx.get("ZED___z@z.co")).toHaveLength(1);
    expect(idx.get("SAME___x")).toHaveLength(1); // not counted twice
  });
});

describe("statusOptions", () => {
  const rows = [
    c({ client_id: "a" }),
    c({ client_id: "b" }),
    c({ client_id: "d" }),
    c({ client_id: "e" }),
  ];
  const queue = new Map([
    ["a", [{ queue_status: "WAITING_APPROVAL" }]],
    ["b", [{ queue_status: "SENT" }]],
    ["d", [{ queue_status: "SENT" }]],
  ]);
  it("lists only the statuses that clients have, with how many", () => {
    expect(statusOptions(rows, queue, TODAY, "")).toEqual([
      ["awaiting", "Pending approval", 1],
      ["reminded", "Reminder sent", 2],
      ["none", "Not in this week's queue", 1],
    ]);
  });
  it("keeps the picked status even when no client has it", () => {
    expect(statusOptions(rows, queue, TODAY, "escalated")).toContainEqual([
      "escalated",
      "Escalated to AR",
      0,
    ]);
  });
});

describe("channels and search", () => {
  it("the same reachable channels as the Contact dialog", () => {
    expect(channelChips(c({ phone: "0917 123 4567", email: "pk@x.co" }))).toEqual([
      "Email",
      "SMS",
      "Viber",
      "WhatsApp",
      "Call",
    ]);
    expect(channelChips(c({ phone: "12345" }))).toEqual([]);
  });
  it("says why a row matched a search", () => {
    expect(matchReason(c({ client_name: "Binalot Inc" }), "binalot")).toBe("");
    expect(
      matchReason(c({ client_name: "Bienvenido Food", contact_person: "Ana Binalot" }), "binalot"),
    ).toBe("Contact: Ana Binalot");
    expect(matchReason(c({ client_name: "X", invoice_numbers: "29092, 30001" }), "29092")).toBe(
      "Invoice 29092",
    );
  });
});
