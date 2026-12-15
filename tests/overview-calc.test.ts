import { describe, expect, it } from "vitest";
import { promiseForCall, queueBreakdown } from "../src/lib/overview-calc";

describe("queueBreakdown (Overview 'In the queue')", () => {
  it("counts only what is still waiting; sent and skipped are shown apart; stale ignored", () => {
    const rows = [
      ...Array.from({ length: 3 }, () => ({
        queue_status: "WAITING_APPROVAL",
        collection_amount: 100,
      })),
      { queue_status: "WAITING_QUOTA", collection_amount: 50 },
      { queue_status: "SENT", collection_amount: 999 },
      { queue_status: "SKIPPED_MULTIBRANCH", collection_amount: 999 },
      { queue_status: "SKIPPED_SALESPERSON", collection_amount: 999 },
      { queue_status: "STALE", collection_amount: 999 },
      { queue_status: "", collection_amount: 999 },
    ];
    expect(queueBreakdown(rows)).toEqual({ waiting: 4, waitingAmount: 350, sent: 1, skipped: 2 });
  });
});

describe("promiseForCall (Voice 'Promises to pay - confirmed on a call')", () => {
  const call = {
    client_id: "A___1",
    startedAt: "2026-11-11T06:04:00Z",
    endedAt: "2026-11-11T06:05:30Z",
  };
  const p = (o: Record<string, string>) => ({
    client_id: "A___1",
    channel: "VOICE",
    recorded_at: "2026-11-11T06:05:00Z",
    ...o,
  });
  it("a promise saved during the call or right after it belongs to the call", () => {
    expect(promiseForCall([p({})], call)).toBeTruthy();
    expect(promiseForCall([p({ recorded_at: "2026-11-11T06:15:00Z" })], call)).toBeTruthy();
  });
  it("an older promise, another channel or another client does not", () => {
    expect(promiseForCall([p({ recorded_at: "2026-11-04T06:05:00Z" })], call)).toBeUndefined();
    expect(promiseForCall([p({ channel: "EMAIL" })], call)).toBeUndefined();
    expect(promiseForCall([p({ client_id: "B___1" })], call)).toBeUndefined();
    expect(promiseForCall([p({ recorded_at: "2026-11-11T07:00:00Z" })], call)).toBeUndefined();
  });
});

describe("this week's queue, by client (reminder engine)", () => {
  it("counts each approved client once; not-approved and skipped clients are not in the queue", async () => {
    const { weekQueue } = await import("../src/lib/overview-calc");
    const r = (id: string, kind: string, st: string, amt = 100) => ({
      client_id: id,
      kind,
      queue_status: st,
      collection_amount: amt,
    });
    const q = weekQueue([
      r("A", "TEXT", "PENDING"), r("A", "CALL", "WAITING_SCHEDULE"),
      r("B", "TEXT", "SENT", 50), r("B", "CALL", "LOCKED", 50),
      r("C", "TEXT", "SUPPRESSED"), r("C", "CALL", "SUPPRESSED"),
      r("D", "TEXT", "CALL_NOT_REACHED"), r("D", "CALL", "CALL_NOT_REACHED"),
      r("E", "TEXT", "WAITING_APPROVAL"), r("F", "TEXT", "SKIPPED"), r("G", "TEXT", "STALE"),
    ]); // prettier-ignore
    expect(q).toEqual({
      approved: 4,
      waiting: 1,
      waitingAmount: 100,
      contacted: 1,
      paused: 1,
      needsAttention: 1,
    });
  });
  it("a client is contacted once its text or its call went out", async () => {
    const { weekQueue } = await import("../src/lib/overview-calc");
    const q = weekQueue([
      { client_id: "A", kind: "TEXT", queue_status: "DELIVERED", collection_amount: 1 },
      { client_id: "A", kind: "CALL", queue_status: "WAITING_SCHEDULE", collection_amount: 1 },
    ]);
    expect(q.contacted).toBe(1);
    expect(q.waiting).toBe(0);
  });
});

describe("week figures from the backend's weekly report", () => {
  it("this week and the change from last week", async () => {
    const { weekFigures } = await import("../src/lib/overview-calc");
    const sum = (x: number) => ({
      approvals: { batches: 1, clients: x, invoices: 2, amount: 1000 * x },
      texts: { sent: x, failed: 0, fallback: 0, delivered: 0, by_channel: {} },
      calls: { placed: x, picked_up: 1, not_reached: 0 },
      replies: { total: x, by_channel: {} },
      promises: x,
      escalations: { opened: 0, resolved: 0 },
      collected: { amount: 500 * x, invoices: x },
    }); // prettier-ignore
    const f = weekFigures({ week_start: "2026-12-07", week_end: "2026-12-13", summary: sum(4), previous: sum(2) });
    expect(f).toMatchObject({
      week: "Dec 7 – Dec 13",
      approved: { now: 4, before: 2 },
      approvedAmount: 4000,
      collected: { now: 2000, before: 1000 },
      texts: { now: 4, before: 2 },
      callsAnswered: { now: 1, before: 1 },
      promises: { now: 4, before: 2 },
      replies: { now: 4, before: 2 },
    });
    expect(weekFigures(null)).toBeNull();
  }); // prettier-ignore

  it("manual contacts (Clients -> Contact) are their own line, 0 for weeks before they existed", async () => {
    const { weekFigures } = await import("../src/lib/overview-calc");
    const base = {
      approvals: { clients: 1, amount: 1 }, texts: { sent: 3 }, calls: { placed: 2, picked_up: 1 },
      replies: { total: 0 }, promises: 0, collected: { amount: 0 },
    }; // prettier-ignore
    const f = weekFigures({
      week_start: "2026-12-14", week_end: "2026-12-20",
      summary: { ...base, manual: { texts: 2, calls: 1, failed: 0, not_reached: 0 } }, previous: base,
    }); // prettier-ignore
    expect(f?.manual).toEqual({ now: 3, before: 0 });
    expect(f?.texts).toEqual({ now: 3, before: 3 });
  });
});
