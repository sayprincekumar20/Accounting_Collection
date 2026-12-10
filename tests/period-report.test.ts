import { describe, expect, it } from "vitest";
import {
  actionRows,
  clientRows,
  dayRows,
  periodFileName,
  summaryRows,
  type PeriodSummary,
} from "../src/lib/period-report";

const sum = (over: Partial<PeriodSummary> = {}): PeriodSummary => ({
  approvals: { batches: 1, clients: 2, invoices: 3, amount: 1300 },
  texts: { sent: 4, failed: 1, fallback: 1, delivered: 3, by_channel: { sms: 3, email: 1 } },
  calls: { placed: 2, picked_up: 1, not_reached: 1 },
  replies: { total: 2, by_channel: { sms: 2 } },
  promises: 1,
  escalations: { opened: 1, resolved: 0 },
  collected: { amount: 600, invoices: 1 },
  ...over,
});

describe("daily and weekly report sheets", () => {
  it("summary: every figure on its own row, with last week beside it when given", () => {
    const rows = summaryRows("WEEK DEC 7 - DEC 13, 2026", sum(), sum({ promises: 0 }));
    expect(rows[0]).toEqual(["WEEK DEC 7 - DEC 13, 2026"]);
    expect(rows).toContainEqual(["Texts sent", 4, 4]);
    expect(rows).toContainEqual(["  by SMS", 3, 3]);
    expect(rows).toContainEqual(["Promises to pay", 1, 0]);
    expect(rows).toContainEqual(["Collected on approved invoices", 600, 600]);
    expect(rows.find((r) => r[0] === "Figure")).toEqual(["Figure", "This week", "Last week"]);
  });

  it("summary of one day has no comparison column", () => {
    const rows = summaryRows("DECEMBER 10, 2026", sum());
    expect(rows.find((r) => r[0] === "Figure")).toEqual(["Figure", "Value"]);
    expect(rows).toContainEqual(["Calls picked up", 1]);
  });

  it("day by day: one row per day, Monday first", () => {
    const rows = dayRows([
      { date: "2026-12-07", summary: sum({ promises: 0 }) },
      { date: "2026-12-08", summary: sum() },
    ]);
    expect(rows[0]![0]).toBe("DAY");
    expect(rows[1]!.slice(0, 2)).toEqual(["Mon Dec 7", 1]);
    expect(rows[2]![0]).toBe("Tue Dec 8");
  });

  it("clients: one row per client, the test account marked", () => {
    const rows = clientRows([
      {
        client: "Acme Foods",
        approved: true,
        texts_sent: 1,
        texts_failed: 0,
        fallback: true,
        calls: 1,
        picked_up: true,
        not_reached: false,
        replies: 1,
        promise_date: "2026-12-11",
        escalated: false,
        collected: 600,
        test_account: false,
      },
      {
        client: "ZOHO FORM TEST ACCOUNT",
        approved: true,
        texts_sent: 0,
        texts_failed: 0,
        fallback: false,
        calls: 0,
        picked_up: false,
        not_reached: false,
        replies: 0,
        promise_date: "",
        escalated: false,
        collected: 0,
        test_account: true,
      },
    ]);
    expect(rows[1]).toEqual([
      "Acme Foods",
      "Yes",
      1,
      0,
      "Yes",
      1,
      "Yes",
      "No",
      1,
      { date: "2026-12-11" },
      "No",
      600,
    ]);
    expect(rows[2]![0]).toBe("ZOHO FORM TEST ACCOUNT (test)");
  });

  it("actions: Manila time, client, what happened", () => {
    const rows = actionRows([
      { at: "2026-12-10T01:05:00+00:00", client: "Acme Foods", what: "Text sent (sms)" },
    ]);
    expect(rows[0]).toEqual(["TIME (MANILA)", "CLIENT", "WHAT HAPPENED"]);
    expect(rows[1]).toEqual(["2026-12-10 09:05", "Acme Foods", "Text sent (sms)"]);
  });

  it("file names say the day or the Monday-Sunday week", () => {
    expect(periodFileName("daily", "2026-12-10")).toBe("Daily report - 2026-12-10.xlsx");
    expect(periodFileName("weekly", "2026-12-07")).toBe(
      "Weekly report - 2026-12-07 to 2026-12-13.xlsx",
    );
  });
});
