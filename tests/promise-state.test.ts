import { describe, expect, it } from "vitest";
import { isActiveEscalation, isActivePromise, isHold } from "../src/lib/promise-state";

describe("promise and escalation state", () => {
  it("a promise to pay is active only while open", () => {
    expect(isActivePromise({ status: "open", reason: "payment_promise" })).toBe(true);
    expect(isActivePromise({ status: "cancelled", reason: "payment_promise" })).toBe(false);
    expect(isActivePromise({ status: "kept", reason: "payment_promise" })).toBe(false);
    expect(isActivePromise({ status: "broken", reason: "payment_promise" })).toBe(false);
  });
  it("an investigation hold is a hold, never a promise to pay", () => {
    expect(isActivePromise({ status: "open", reason: "investigation_hold" })).toBe(false);
    expect(isHold({ status: "open", reason: "investigation_hold" })).toBe(true);
    expect(isHold({ status: "cancelled", reason: "investigation_hold" })).toBe(false);
  });
  it("old n8n rows without a status count as open", () => {
    expect(isActivePromise({ reason: "payment_promise" })).toBe(true);
  });
  it("an escalation is active while open or in progress", () => {
    for (const st of ["OPEN", "open", "in_progress", "IN_PROGRESS", "", undefined])
      expect(isActiveEscalation({ status: st })).toBe(true);
    for (const st of ["DONE", "resolved", "RESOLVED"])
      expect(isActiveEscalation({ status: st })).toBe(false);
  });
});
