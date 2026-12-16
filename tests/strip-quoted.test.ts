// Email previews show what the client wrote, not the quoted reminder under it (it carried personal addresses).
import { describe, expect, it } from "vitest";
import { stripQuoted } from "../src/lib/strip-quoted";

describe("stripQuoted", () => {
  it("cuts Gmail's 'On … wrote:' and everything after it", () => {
    expect(
      stripQuoted(
        "can i pay half now!  On Wed, 16 Dec 2026 at 10:30, Rare Global Food <ar@x.com> wrote: > Hi Rishi",
      ),
    ).toBe("can i pay half now!");
  });
  it("cuts quoted lines starting with >", () => {
    expect(
      stripQuoted("Thanks, will pay Friday\n> Hi, you have 1 overdue invoice\n> Thank you"),
    ).toBe("Thanks, will pay Friday");
  });
  it("cuts an Outlook 'From:' header block", () => {
    expect(stripQuoted("Noted.\n\nFrom: AR Team <ar@x.com>\nSent: Monday")).toBe("Noted.");
  });
  it("keeps a message with nothing quoted, and gives something when it is all quote", () => {
    expect(stripQuoted("Paid na po")).toBe("Paid na po");
    expect(stripQuoted("> only a quote")).toBe("(quoted reply)");
  });
});
