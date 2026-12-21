import { describe, expect, it } from "vitest";
import { recentWeeks } from "../src/lib/cycle";

describe("the weeks offered by the Weekly report (Monday to Sunday, Manila)", () => {
  it("starts with this week, then last week, then earlier weeks, newest first", () => {
    const weeks = recentWeeks(new Date("2026-12-23T12:00:00+08:00"), 4);
    expect(weeks).toEqual([
      { value: "2026-12-21", label: "Dec 21 – Dec 27 (this week)" },
      { value: "2026-12-14", label: "Dec 14 – Dec 20 (last week)" },
      { value: "2026-12-07", label: "Dec 7 – Dec 13" },
      { value: "2026-11-30", label: "Nov 30 – Dec 6" },
    ]);
  });
  it("on a Sunday, this week is still the week that ends that day", () => {
    expect(recentWeeks(new Date("2026-12-27T20:00:00+08:00"), 1)[0]!.value).toBe("2026-12-21");
  });
});
