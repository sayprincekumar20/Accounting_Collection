import { describe, expect, it } from "vitest";
import { buildBrief } from "../src/lib/assistant/brief";

describe("morning brief", () => {
  const now = new Date("2026-12-11T01:00:00Z"); // Friday 09:00 Manila
  it("due today, calls not reached, new escalations in the last day, replies waiting", () => {
    const b = buildBrief({
      now,
      plan: {
        days: [
          { date: "2026-12-10", clients: [{ client: "Yesterday Co", text: "SENT", call: "LOCKED" }] },
          { date: "2026-12-11", clients: [{ client: "Today Co", text: "PENDING", call: "WAITING_SCHEDULE" }] },
        ],
      },
      notReached: [{ payer: "Hard To Reach", reason: "no answer", attempts: 3 }],
      escalations: [
        { client_name: "New Case", status: "OPEN", timestamp: "2026-12-10T05:00:00Z", reason: "paid claim" },
        { client_name: "Old Case", status: "OPEN", timestamp: "2026-12-01T05:00:00Z", reason: "x" },
        { client_name: "Closed", status: "DONE", timestamp: "2026-12-10T06:00:00Z", reason: "x" },
      ],
      drafts: [{ id: 1 }, { id: 2 }],
    }); // prettier-ignore
    expect(b.due_today).toEqual([
      { client: "Today Co", text: "PENDING", call: "WAITING_SCHEDULE" },
    ]);
    expect(b.not_reached).toEqual([{ client: "Hard To Reach", reason: "no answer", attempts: 3 }]);
    expect(b.new_escalations).toEqual([{ client: "New Case", reason: "paid claim" }]);
    expect(b.drafts_waiting).toBe(2);
  });
  it("missing sources give null, not zero", () => {
    const b = buildBrief({ now, plan: null, notReached: null, escalations: null, drafts: null });
    expect(b).toMatchObject({
      due_today: null,
      not_reached: null,
      new_escalations: null,
      drafts_waiting: null,
    });
  });
});
