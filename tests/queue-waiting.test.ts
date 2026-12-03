import { describe, expect, it } from "vitest";
import { isWaiting } from "../src/lib/queue-waiting";

describe("isWaiting", () => {
  it("is true for entries still waiting for approval, the collection day, a send or quota", () => {
    for (const s of ["WAITING_APPROVAL", "waiting_schedule", "PENDING", "Waiting_Quota"]) {
      expect(isWaiting(s)).toBe(true);
    }
  });
  it("is false for everything that is done, blocked or set aside", () => {
    for (const s of [
      "SENT",
      "FAILED",
      "HELD",
      "SUPPRESSED",
      "PAID",
      "STALE",
      "SKIPPED_MULTIBRANCH",
      "",
      null,
    ]) {
      expect(isWaiting(s)).toBe(false);
    }
  });
});
