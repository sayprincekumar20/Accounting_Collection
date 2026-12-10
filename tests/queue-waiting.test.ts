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
  it("is not yet while it waits for its planned day (the Planned day column names the day)", () => {
    expect(
      agentState({ queue_status: "WAITING_SCHEDULE", collection_schedule: "Every Friday" }),
    ).toEqual({ progress: "not_yet", label: "Not yet", note: "waits for its planned day" });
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

describe("engine statuses on the Queue page", () => {
  it("every approved state of the engine stays in the queue, including paused, delivered and called", async () => {
    const { isInQueue } = await import("../src/lib/queue-waiting");
    for (const st of [
      "PENDING",
      "WAITING_SCHEDULE",
      "WAITING_QUOTA",
      "SENT",
      "DELIVERED",
      "FAILED",
      "CALLING",
      "LOCKED",
      "CALL_NOT_REACHED",
      "SUPPRESSED",
    ])
      // prettier-ignore
      expect(isInQueue(st), st).toBe(true);
    for (const st of ["WAITING_APPROVAL", "SKIPPED", "STALE"])
      expect(isInQueue(st), st).toBe(false);
  });

  it("the agent column names what really happened", async () => {
    const { agentState } = await import("../src/lib/queue-waiting");
    expect(agentState({ queue_status: "DELIVERED" })).toMatchObject({
      progress: "sent",
      label: "Delivered",
    });
    expect(agentState({ queue_status: "CALL_NOT_REACHED" })).toMatchObject({
      progress: "failed",
      label: "Not reached",
    });
    expect(agentState({ queue_status: "CALLING" })).toMatchObject({
      progress: "tried",
      label: "Calling",
    });
    expect(agentState({ queue_status: "LOCKED" })).toMatchObject({
      progress: "sent",
      label: "Call answered",
    });
    expect(agentState({ queue_status: "SUPPRESSED" })).toMatchObject({
      progress: "not_yet",
      label: "Paused",
    });
    expect(agentState({ queue_status: "WAITING_SCHEDULE" }).note).toBe("waits for its planned day");
  });

  it("the status filter has only the choices the engine produces", async () => {
    const { QUEUE_FILTERS, matchesQueueFilter } = await import("../src/lib/queue-waiting");
    expect(QUEUE_FILTERS.map((f) => f.label)).toEqual([
      "Approved this week (default)",
      "Waiting for planned day",
      "Ready to send",
      "Waiting on daily limit",
      "Sent or call answered",
      "Failed",
      "Call not reached",
      "Paused (promise or escalation)",
      "Not contacted (5+ branches, owner, internal)",
      "Earlier weeks",
    ]);
    expect(matchesQueueFilter("q_SENT", "DELIVERED")).toBe(true);
    expect(matchesQueueFilter("q_SENT", "LOCKED")).toBe(true);
    expect(matchesQueueFilter("q_SKIPPED", "SKIPPED")).toBe(true);
    expect(matchesQueueFilter("q_NOT_REACHED", "CALL_NOT_REACHED")).toBe(true);
    expect(matchesQueueFilter("q_PENDING", "SENT")).toBe(false);
  });
});

describe("byClient: one Queue Entries row per client", () => {
  const row = (id: string, client: string, kind: string, extra: Record<string, unknown> = {}) => ({
    queue_id: id,
    client_id: client,
    kind,
    queue_status: "PENDING",
    sent_date: "",
    ...extra,
  });

  it("puts a client's text row and call row on one line, in queue order", async () => {
    const { byClient } = await import("../src/lib/queue-waiting");
    const out = byClient([row("1", "A", "TEXT"), row("2", "B", "TEXT"), row("3", "A", "CALL")]);
    expect(out.map((c) => [c.key, c.text?.queue_id, c.call?.queue_id])).toEqual([
      ["A", "1", "3"],
      ["B", "2", undefined],
    ]);
  });

  it("treats a row without a kind (n8n) as the text row, and a call-only client has no text", async () => {
    const { byClient } = await import("../src/lib/queue-waiting");
    const out = byClient([row("1", "A", ""), row("2", "C", "CALL")]);
    expect(out[0].text?.queue_id).toBe("1");
    expect(out[1].text).toBeUndefined();
    expect(out[1].call?.queue_id).toBe("2");
  });

  it("keeps a second text row of the same client on its own line rather than dropping it", async () => {
    const { byClient } = await import("../src/lib/queue-waiting");
    const out = byClient([row("1", "A", "TEXT"), row("2", "A", "TEXT")]);
    expect(out.map((c) => c.text?.queue_id)).toEqual(["1", "2"]);
  });

  it("the client's last sent date is the latest of its rows", async () => {
    const { byClient } = await import("../src/lib/queue-waiting");
    const [c] = byClient([
      row("1", "A", "TEXT", { sent_date: "2026-12-09T02:00:00Z" }),
      row("2", "A", "CALL", { sent_date: "2026-12-10T05:00:00Z" }),
    ]);
    expect(c.sentDate).toBe("2026-12-10T05:00:00Z");
  });
});
