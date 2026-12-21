import { describe, expect, it } from "vitest";
import { approvalWeek } from "../src/lib/cycle";

const manila = (iso: string) => new Date(iso + "+08:00");
const day = (ms: number) => new Date(ms).toISOString().slice(0, 10);

describe("the week an approval made now counts for (Monday to Sunday, Manila)", () => {
  it("is this week from Monday to Friday", () => {
    for (const d of ["2026-12-21T00:00:01", "2026-12-23T12:00:00", "2026-12-25T23:59:00"]) {
      const w = approvalWeek(manila(d));
      expect([day(w.startMs), day(w.endMs)]).toEqual(["2026-12-21", "2026-12-27"]);
    }
  });
  it("is next week on Saturday and Sunday (a weekend approval counts for the next week)", () => {
    for (const d of ["2026-12-26T09:00:00", "2026-12-27T23:59:00"]) {
      const w = approvalWeek(manila(d));
      expect([day(w.startMs), day(w.endMs)]).toEqual(["2026-12-28", "2027-01-03"]);
    }
  });
});
