import { describe, expect, it } from "vitest";
import {
  ago,
  gateRows,
  importText,
  manila,
  runProblem,
  scheduleText,
  sortModules,
  usedPercent,
  type SyncRunRow,
} from "@/lib/purchases-status";

describe("gateRows", () => {
  it("names each scope and puts the organisation first", () => {
    const rows = gateRows([
      { scope: "svc:826683343:purchases", this_minute: 0, today: 695, day_limit: 800 },
      { scope: "org:826683343", this_minute: 0, today: 1458, day_limit: null },
      { scope: "svc:826683343:core", this_minute: 0, today: 763, day_limit: null },
    ]);
    expect(rows.map((r) => r.label)).toEqual([
      "Whole Zoho organisation",
      "Collections (rgf-core)",
      "Purchases",
    ]);
  });
});

describe("usedPercent", () => {
  it("is a share of the limit, or null without one", () => {
    expect(usedPercent(695, 800)).toBe(87);
    expect(usedPercent(1458, null)).toBeNull();
    expect(usedPercent(900, 800)).toBe(100);
  });
});

describe("importText", () => {
  it("says where a paused import continues", () => {
    expect(
      importText({ module: "bills", import_status: "paused", import_next_page: 3, records: 424 }),
    ).toBe("Paused, continues at page 3");
    expect(importText({ module: "bills", import_status: "done", records: 1 })).toBe("Imported");
    expect(importText({ module: "bills", import_status: "pending", records: 0 })).toBe(
      "Not started",
    );
  });
});

describe("scheduleText", () => {
  it("says when the runs happen, in Manila time", () => {
    expect(scheduleText({ enabled: true, nightly_hour: 2, weekly_day: 6, attention: [] })).toBe(
      "Nightly at 2:00 AM, weekly check on Sunday (Manila time)",
    );
    expect(scheduleText({ enabled: false, nightly_hour: 2, weekly_day: 6, attention: [] })).toMatch(
      /^Off/,
    );
  });
});

describe("ago and manila", () => {
  it("reads times in plain words", () => {
    const now = new Date("2026-12-22T06:44:00Z");
    expect(ago("2026-12-22T06:39:00Z", now)).toBe("5 min ago");
    expect(ago("2026-12-22T02:13:04Z", now)).toBe("5 h ago");
    expect(ago(null, now)).toBe("—");
    expect(manila("2026-12-22T02:13:04Z")).toContain("10:13");
  });
});

describe("runProblem", () => {
  it("calls a budget pause what it is", () => {
    const r = { errors: [{ error: "Zoho budget: x", budget: true }] } as SyncRunRow;
    expect(runProblem(r)).toBe("Paused: Zoho budget for today used up");
    expect(runProblem({ errors: [] } as unknown as SyncRunRow)).toBeNull();
  });
});

describe("sortModules", () => {
  it("lists reference data first, then Zoho's Purchases order", () => {
    const ms = ["bills", "vendors", "accounts", "expenses"].map((m) => ({
      module: m,
      import_status: "done",
      records: 0,
    }));
    expect(sortModules(ms).map((m) => m.module)).toEqual([
      "accounts",
      "vendors",
      "expenses",
      "bills",
    ]);
  });
});
