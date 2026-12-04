import { describe, expect, it } from "vitest";
import {
  actionsTaken,
  companyOf,
  countByView,
  inView,
  needsCloseLook,
  type ReplyDraft,
} from "@/lib/reply-drafts";

const d = (over: Partial<ReplyDraft> = {}): ReplyDraft => ({
  id: 1,
  client_id: "ACME___a@x.ph",
  channel: "email",
  reply_text: "Thanks",
  inbound_text: "we pay friday",
  status: "draft",
  summary: "",
  notified_ar: false,
  promise_recorded: false,
  guard_notes: [],
  tool_log: [],
  created_at: "2026-12-04T00:00:00Z",
  reviewed_by: "",
  ...over,
});

describe("views", () => {
  it("sorts drafts into review, held back and decided", () => {
    const rows = [
      d({ status: "draft" }),
      d({ status: "suppressed" }),
      d({ status: "approved" }),
      d({ status: "rejected" }),
    ];
    expect(countByView(rows)).toEqual({ review: 1, held: 1, decided: 2 });
    expect(inView(d({ status: "sent" }), "decided")).toBe(true);
  });
  it("handles an empty list", () => {
    expect(countByView([])).toEqual({ review: 0, held: 0, decided: 0 });
  });
});

describe("actionsTaken", () => {
  it("describes real actions only, and counts lookups", () => {
    const rows = actionsTaken(
      d({
        tool_log: [
          { name: "record_payment_promise", ok: true },
          { name: "notify_ar_team", ok: false },
          { name: "check_invoice_by_number", ok: true },
          { name: "search_payments_received", ok: true },
        ],
      }),
    );
    expect(rows).toContain("Recorded a payment promise");
    expect(rows).not.toContain("Raised a case for the AR team");
    expect(rows).toContain("2 Zoho lookups");
    expect(rows).toContain("A tool failed: check before approving");
  });
  it("is empty when the agent only replied", () => {
    expect(actionsTaken(d())).toEqual([]);
  });
});

describe("needsCloseLook", () => {
  it("flags guard notes and failed tools", () => {
    expect(needsCloseLook(d())).toBe(false);
    expect(needsCloseLook(d({ guard_notes: ["x"] }))).toBe(true);
    expect(needsCloseLook(d({ tool_log: [{ name: "a", ok: false }] }))).toBe(true);
  });
});

describe("companyOf", () => {
  it("takes the company part", () => {
    expect(companyOf("ACME___a@x.ph")).toBe("ACME");
    expect(companyOf("PLAIN")).toBe("PLAIN");
  });
});
