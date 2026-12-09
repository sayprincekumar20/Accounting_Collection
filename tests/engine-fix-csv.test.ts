import { describe, expect, it } from "vitest";
import { FIX_CSV_HEADER, fixCsvRows } from "../src/lib/engine-fix";

describe("Contacts to fix download", () => {
  it("has one column per thing AR needs to fix the account in Zoho", () => {
    expect(FIX_CSV_HEADER).toEqual([
      "Client",
      "Problem",
      "Accounts involved",
      "Invoices",
      "How to fix",
      "Code",
    ]);
  });

  it("writes the plain label, the accounts, the invoices and the how-to-fix", () => {
    const rows = fixCsvRows([
      {
        payer_name: "Alpha Co",
        code: "LOOP",
        detail: "I1, I2",
        chain: "Alpha Co > Beta Co",
        label: "Parent accounts form a loop",
        how_to_fix: "Clear one Parent Account.",
      },
    ]);
    expect(rows).toEqual([
      [
        "Alpha Co",
        "Parent accounts form a loop",
        "Alpha Co > Beta Co",
        "I1, I2",
        "Clear one Parent Account.",
        "LOOP",
      ],
    ]);
  });

  it("falls back to the code and empty cells when core sends no label", () => {
    expect(fixCsvRows([{ payer_name: "Gamma", code: "NO_CONTACT", detail: "I9" }])).toEqual([
      ["Gamma", "NO_CONTACT", "", "I9", "", "NO_CONTACT"],
    ]);
  });

  it("sorts by problem then client so AR can work through one kind at a time", () => {
    const rows = fixCsvRows([
      { payer_name: "B", code: "NO_MOBILE", detail: "1", label: "No mobile number" },
      { payer_name: "A", code: "NO_CONTACT", detail: "2", label: "No phone or email" },
      { payer_name: "A", code: "NO_MOBILE", detail: "3", label: "No mobile number" },
    ]);
    expect(rows.map((r) => `${r[1]}|${r[0]}`)).toEqual([
      "No mobile number|A",
      "No mobile number|B",
      "No phone or email|A",
    ]);
  });
});
