// Recent payment promises on the Overview: one row per client, newest first, and a promise past its date says so.
import { describe, expect, it } from "vitest";
import { recentPromises } from "../src/lib/recent-promises";

const p = (client_name: string, promise_date: string, recorded_at: string, status = "open") => ({
  client_name, channel: "VOICE", reason: "payment_promise", promise_date, recorded_at, status,
}); // prettier-ignore

describe("recentPromises", () => {
  it("keeps each client's newest promise only, newest first", () => {
    const out = recentPromises(
      [
        p("Acme", "2026-11-16", "2026-11-10T01:00:00Z"),
        p("Acme", "2026-11-16", "2026-11-10T01:00:00Z"),
        p("Acme", "2026-12-20", "2026-12-15T01:00:00Z"),
        p("Beta", "2026-12-18", "2026-12-14T01:00:00Z"),
      ],
      "2026-12-16",
    );
    expect(out.map((x) => [x.client_name, x.promise_date])).toEqual([
      ["Acme", "2026-12-20"],
      ["Beta", "2026-12-18"],
    ]);
  });
  it("marks an open promise whose date has passed as past due, and keeps the backend's kept or broken", () => {
    const out = recentPromises(
      [
        p("Old", "2026-11-16", "2026-11-10T01:00:00Z"),
        p("Kept", "2026-11-20", "2026-11-11T01:00:00Z", "kept"),
        p("Soon", "2026-12-18", "2026-12-14T01:00:00Z"),
      ],
      "2026-12-16",
    );
    const by = Object.fromEntries(out.map((x) => [x.client_name, x.state]));
    expect(by).toEqual({ Old: "Past due", Kept: "Kept", Soon: "Open" });
  });
});
