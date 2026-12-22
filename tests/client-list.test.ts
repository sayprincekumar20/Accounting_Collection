import { describe, expect, it } from "vitest";
import {
  aging,
  channelChips,
  invoiceCount,
  clientSummary,
  matchReason,
  money,
  queueIndex,
  statusOptions,
  dayDate,
  reminderStatus,
  sortClients,
  type EngineFix,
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

describe("reminderStatus: four statuses", () => {
  const st = (
    rows: { queue_status: string; reason?: string; planned_day?: string }[],
    extra: Partial<ListClient> = {},
    fix?: EngineFix,
  ) =>
    reminderStatus(c({ overdue_total: 1000, phone: "639171234567", ...extra }), rows, TODAY, fix);

  it("approved for this week, with how far it got", () => {
    const s = st([{ queue_status: "PENDING", planned_day: "2026-12-16" }]);
    expect(s.label).toBe("Approved for this week");
    expect(s.detail).toBe("Scheduled: 16 Dec 2026");
    expect(st([{ queue_status: "SENT" }, { queue_status: "CALL_NOT_REACHED" }]).detail).toBe(
      "Call not reached",
    );
    expect(st([{ queue_status: "SENT" }, { queue_status: "CALL_CONNECTED" }]).detail).toBe(
      "Reminder sent",
    );
    expect(st([{ queue_status: "FAILED" }, { queue_status: "SENT" }]).detail).toBe(
      "Failed to send",
    );
    expect(st([{ queue_status: "WAITING_QUOTA" }]).detail).toBe("Waiting: daily limit reached");
  });

  it("pending approval while Accounting has not approved", () => {
    const s = st([{ queue_status: "WAITING_APPROVAL" }, { queue_status: "WAITING_APPROVAL" }]);
    expect(s.label).toBe("Pending approval");
    expect(s.detail).toBe("");
    expect(s.hint).toMatch(/not approved/i);
  });

  it("not contacted by rule, with the engine's reason", () => {
    const s = st([
      { queue_status: "SKIPPED", reason: "6 branches: statement PDF only, never contacted" },
    ]);
    expect(s.label).toBe("Not contacted (by rule)");
    expect(s.hint).toBe("6 branches: statement PDF only, never contacted");
    expect(st([{ queue_status: "SUPPRESSED", reason: "open payment promise" }]).hint).toBe(
      "Paused: open payment promise",
    );
    expect(st([{ queue_status: "STALE" }]).hint).toMatch(/paid or changed/i);
    expect(st([], { overdue_total: 0 }).hint).toMatch(/nothing overdue/i);
  });

  it("missing contact details when the engine could not build a reminder from Zoho", () => {
    const fix: EngineFix = {
      code: "NO_CONTACT",
      label: "No Accounting or Primary contact",
      how_to_fix: "Tag a contact as Accounting in Zoho CRM.",
      chain: "",
      payer_name: "GOOD EATS",
      detail: "32142",
    };
    const s = st([], {}, fix);
    expect(s.label).toBe("Missing contact details");
    expect(s.hint).toBe(
      "No Accounting or Primary contact. Tag a contact as Accounting in Zoho CRM.",
    );
    const loop = st(
      [],
      {},
      {
        ...fix,
        code: "LOOP",
        label: "Parent loop",
        how_to_fix: "Remove one parent.",
        chain: "A > B",
      },
    );
    expect(loop.hint).toBe("Parent loop (A > B). Remove one parent.");
    expect(st([], { phone: "", email: "" }).label).toBe("Missing contact details");
  });

  it("a client simply not in this week's list is said plainly, not hidden", () => {
    const s = st([]);
    expect(s.label).toBe("Not contacted (by rule)");
    expect(s.hint).toMatch(/not in this week's reminder list/i);
  });
});

describe("balance and client details", () => {
  it("counts the open invoices", () => {
    expect(invoiceCount(c({ invoice_numbers: "29092, 30001,30002" }))).toBe(3);
    expect(invoiceCount(c({ invoice_numbers: "" }))).toBe(0);
    expect(invoiceCount(c({ invoice_numbers: "MS 20072, MS 20092" }))).toBe(2); // numbers with a space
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
    c({ client_id: "a", overdue_total: 5, phone: "639171234567" }),
    c({ client_id: "b", overdue_total: 5, phone: "639171234567" }),
    c({ client_id: "d", overdue_total: 5, phone: "639171234567" }),
    c({ client_id: "e", overdue_total: 5 }),
  ];
  const queue = new Map([
    ["a", [{ queue_status: "WAITING_APPROVAL" }]],
    ["b", [{ queue_status: "SENT" }]],
    ["d", [{ queue_status: "SENT" }]],
  ]);
  it("the four statuses, in order, with how many (only those some client has)", () => {
    expect(statusOptions(rows, queue, TODAY, "")).toEqual([
      ["approved", "Approved for this week", 2],
      ["awaiting", "Pending approval", 1],
      ["missing", "Missing contact details", 1],
    ]);
  });
  it("keeps the picked status even when no client has it", () => {
    expect(statusOptions(rows, queue, TODAY, "skipped")).toContainEqual([
      "skipped",
      "Not contacted (by rule)",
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
