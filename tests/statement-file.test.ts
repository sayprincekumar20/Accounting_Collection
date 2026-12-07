import { describe, expect, it } from "vitest";
import { statementFileName } from "../src/lib/statement-file";

describe("statement file name", () => {
  it("is customer - Statement - date (Manila)", () => {
    expect(
      statementFileName(
        "(MANILA WET MARKET) FOUR C'S MEAT TRADING",
        new Date("2026-11-25T03:00:00Z"),
      ),
    ).toBe("(MANILA WET MARKET) FOUR C'S MEAT TRADING - Statement - 2026-11-25.pdf");
  });
  it("uses the Manila day and drops characters Windows refuses", () => {
    expect(statementFileName('A/B: "C"?', new Date("2026-11-25T17:00:00Z"))).toBe(
      "A B C - Statement - 2026-11-26.pdf",
    );
  });
});
