import { describe, expect, it } from "vitest";
import {
  aging,
  channelChips,
  clientSummary,
  matchReason,
  money,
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
    expect(money(2144317.76)).toBe("₱2,144,317.76");
    expect(money(0)).toBe("₱0.00");
    expect(dayDate("2026-12-25")).toBe("25 Dec 2026");
    expect(dayDate("")).toBe("—");
  });
});

describe("reminderStatus", () => {
  it("one plain word for where the client stands this cycle", () => {
    const k = (rows: { queue_status: string }[], extra: Partial<ListClient> = {}) =>
      reminderStatus(c(extra), rows, TODAY).label;
    expect(k([])).toBe("Not queued");
    expect(k([{ queue_status: "WAITING_APPROVAL" }, { queue_status: "WAITING_APPROVAL" }])).toBe(
      "Awaiting approval",
    );
    expect(k([{ queue_status: "PENDING" }])).toBe("Scheduled");
    expect(k([{ queue_status: "SENT" }, { queue_status: "CALL_NOT_REACHED" }])).toBe(
      "Couldn't reach by phone",
    );
    expect(k([{ queue_status: "SENT" }, { queue_status: "CALL_CONNECTED" }])).toBe("Reminded");
    expect(k([{ queue_status: "FAILED" }, { queue_status: "SENT" }])).toBe("Send failed");
    expect(k([{ queue_status: "SKIPPED" }])).toBe("Skipped");
    expect(k([{ queue_status: "SENT" }], { ar_handoff_until: "2026-12-14" })).toBe("Escalated");
    expect(k([{ queue_status: "SUPPRESSED" }], { promise_suppressed_until: "2026-12-20" })).toBe(
      "Paused · promise",
    );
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
        c({ client_id: "a", overdue_total: 100, due_date: "2026-01-01", phone: "09171234567" }),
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
    });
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
