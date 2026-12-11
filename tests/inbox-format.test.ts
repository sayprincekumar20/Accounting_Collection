import { describe, expect, it } from "vitest";
import { displayName, plural, relativeWhen, splitQuoted, waitBadge } from "../src/lib/inbox-format";

const NOW = new Date("2026-12-11T06:00:00Z"); // 2:00 PM in Manila

describe("relativeWhen", () => {
  it("time today, Yesterday, weekday this week, then the date", () => {
    expect(relativeWhen("2026-12-11T02:10:00Z", NOW)).toBe("10:10 AM");
    expect(relativeWhen("2026-12-10T02:10:00Z", NOW)).toBe("Yesterday");
    expect(relativeWhen("2026-12-07T02:10:00Z", NOW)).toBe("Mon");
    expect(relativeWhen("2026-11-11T02:10:00Z", NOW)).toBe("Nov 11");
    expect(relativeWhen("2025-11-11T02:10:00Z", NOW)).toBe("Nov 11, 2025");
  });
});

describe("displayName", () => {
  it("title-cases names stored in capitals, keeps others", () => {
    expect(displayName("ALPHALAND BALESIN ISLAND CLUB INC.")).toBe(
      "Alphaland Balesin Island Club Inc.",
    );
    expect(displayName("Aji-No-Chinmi Co., Inc.")).toBe("Aji-No-Chinmi Co., Inc.");
    expect(displayName("SM CITY OPC")).toBe("SM City OPC");
  });
});

describe("splitQuoted", () => {
  it("folds the quoted earlier message and a signature", () => {
    const t =
      "Good day, paid na po.\n\nOn Tue, 10 Dec 2026 at 9:00 AM AR <ar@x.co> wrote:\n> > Good day po\n> balance";
    expect(splitQuoted(t)).toEqual({
      body: "Good day, paid na po.",
      quoted: "On Tue, 10 Dec 2026 at 9:00 AM AR <ar@x.co> wrote:\n> > Good day po\n> balance",
    });
    expect(splitQuoted("Hi\n> old").body).toBe("Hi");
    expect(splitQuoted("Thanks\n-- \nJuan\nAccounting").body).toBe("Thanks");
    expect(splitQuoted("plain")).toEqual({ body: "plain", quoted: "" });
  });
});

describe("plural and wait badge", () => {
  it("counts read naturally", () => {
    expect(plural(1, "client")).toBe("1 client");
    expect(plural(10, "draft")).toBe("10 drafts");
    expect(plural(2, "open escalation")).toBe("2 open escalations");
  });
  it("amber up to 14 days, red after, said in full", () => {
    expect(waitBadge("2026-12-11T03:00:00Z", NOW)).toEqual({
      text: "Waiting 3 hours",
      urgent: false,
    });
    expect(waitBadge("2026-12-06T06:00:00Z", NOW)).toEqual({
      text: "Waiting 5 days",
      urgent: false,
    });
    expect(waitBadge("2026-11-05T06:00:00Z", NOW)).toEqual({
      text: "Waiting 36 days",
      urgent: true,
    });
  });
});
