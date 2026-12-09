import { describe, expect, it } from "vitest";
import { agentState, amountOnce, isInQueue } from "../src/lib/queue-waiting";

describe("isInQueue", () => {
  it("shows approved entries, tried or not", () => {
    for (const s of ["WAITING_SCHEDULE", "pending", "WAITING_QUOTA", "FAILED", "SENT"]) {
      expect(isInQueue(s)).toBe(true);
    }
  });
  it("hides entries Accounting has not approved, and everything set aside", () => {
    for (const s of [
      "WAITING_APPROVAL",
      "HELD",
      "SUPPRESSED",
      "PAID",
      "STALE",
      "SKIPPED_MULTIBRANCH",
      "",
      null,
    ]) {
      expect(isInQueue(s)).toBe(false);
    }
  });
});

describe("agentState", () => {
  it("is sent when a send date exists", () => {
    expect(
      agentState({ queue_status: "SENT", sent_date: "2026-12-02", preferred_channel: "sms" }),
    ).toMatchObject({ progress: "sent", note: "via sms" });
  });
  it("is failed when the send failed", () => {
    expect(agentState({ queue_status: "FAILED" }).progress).toBe("failed");
  });
  it("is tried when attempted but not sent", () => {
    expect(agentState({ queue_status: "PENDING", attempted_date: "2026-12-03" }).progress).toBe(
      "tried",
    );
  });
  it("is not yet, with the preferred day, while it waits for its collection day", () => {
    expect(
      agentState({ queue_status: "WAITING_SCHEDULE", collection_schedule: "Every Friday" }),
    ).toEqual({ progress: "not_yet", label: "Not yet", note: "waits for Every Friday" });
  });
  it("is not yet and ready to go when pending without a schedule", () => {
    expect(agentState({ queue_status: "PENDING" })).toMatchObject({
      progress: "not_yet",
      note: "ready to go",
    });
  });
});

describe("amountOnce", () => {
  it("counts a client once even when it has a text row and a call row", () => {
    const rows = [
      { client_id: "A", collection_amount: 166.44 },
      { client_id: "A", collection_amount: 166.44 },
      { client_id: "B", collection_amount: 100 },
    ];
    expect(amountOnce(rows)).toBe(266.44);
  });
  it("is zero for no rows and ignores empty amounts", () => {
    expect(amountOnce([])).toBe(0);
    expect(amountOnce([{ client_id: "A", collection_amount: Number.NaN }])).toBe(0);
  });
});
