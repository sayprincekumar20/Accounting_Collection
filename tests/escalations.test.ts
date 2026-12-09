import { describe, expect, it } from "vitest";
import { escalationAge, groupEscalations, type CoreEscalation } from "@/lib/escalations";

const row = (over: Partial<CoreEscalation>): CoreEscalation => ({
  ref: "a-1",
  client_id: "A___a@x.ph",
  client_name: "A",
  channel: "email",
  reason: "dispute",
  summary: "",
  status: "open",
  assigned_to: "",
  created_at: "2026-12-04T00:00:00Z",
  resolved_at: null,
  ...over,
});

describe("groupEscalations", () => {
  it("splits by status and keeps newest first", () => {
    const g = groupEscalations([
      row({ ref: "1", status: "open", created_at: "2026-12-01T00:00:00Z" }),
      row({ ref: "2", status: "open", created_at: "2026-12-03T00:00:00Z" }),
      row({ ref: "3", status: "in_progress" }),
      row({ ref: "4", status: "resolved" }),
    ]);
    expect(g.open.map((r) => r.ref)).toEqual(["2", "1"]);
    expect(g.in_progress).toHaveLength(1);
    expect(g.resolved).toHaveLength(1);
  });
  it("treats an unknown status as open", () => {
    expect(groupEscalations([row({ status: "weird" as never })]).open).toHaveLength(1);
  });
  it("handles an empty list", () => {
    expect(groupEscalations([])).toEqual({ open: [], in_progress: [], resolved: [] });
  });
});

describe("escalationAge", () => {
  const now = new Date("2026-12-04T10:00:00Z");
  it("shows minutes, hours and days", () => {
    expect(escalationAge("2026-12-04T09:30:00Z", now)).toBe("30m");
    expect(escalationAge("2026-12-04T08:00:00Z", now)).toBe("2h");
    expect(escalationAge("2026-12-01T10:00:00Z", now)).toBe("3d");
  });
  it("never goes negative and survives a bad date", () => {
    expect(escalationAge("2026-12-05T10:00:00Z", now)).toBe("0m");
    expect(escalationAge("nope", now)).toBe("");
  });
});
