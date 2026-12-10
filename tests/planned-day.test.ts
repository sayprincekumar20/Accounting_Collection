import { describe, expect, it } from "vitest";
import { plannedDayLabel } from "../src/lib/planned-day";

describe("Queue: the day a client is planned to be texted and called", () => {
  it("names the day and why", () => {
    expect(plannedDayLabel("2026-12-10", "preference")).toEqual({
      day: "Thu, Dec 10",
      why: "Client's preferred day",
    });
    expect(plannedDayLabel("2026-12-09", "default")).toEqual({
      day: "Wed, Dec 9",
      why: "Default (Wed to Fri)",
    });
  });
  it("says when the week has no sending day left, and nothing when not approved", () => {
    expect(plannedDayLabel("", "no_day_left")).toEqual({
      day: "No day left",
      why: "Approved too late this week",
    });
    expect(plannedDayLabel("", "")).toEqual({ day: "", why: "" });
  });
});
