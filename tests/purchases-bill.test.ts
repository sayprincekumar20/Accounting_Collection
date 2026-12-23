import { describe, expect, it } from "vitest";
import { billTotals, figure, quantity } from "@/lib/purchases-bill";
import { moduleDef, sortChoices } from "@/lib/purchases-modules";

describe("a bill's figures, as Zoho Books prints them", () => {
  it("prints real bill 106647-A like Zoho: tax inclusive, VAT, withholding taken off", () => {
    const rows = billTotals({
      is_inclusive_tax: true,
      sub_total: "3594.10",
      sub_total_shown: "4025.39",
      taxes: [{ name: "VAT (12%)", amount: 431.29 }],
      withholding: [{ name: "Service", percentage: 2, amount: 71.88 }],
      adjustment: "0.00",
      total: "3953.51",
      balance: "3953.51",
    });
    expect(rows.map((r) => [r.label, r.value])).toEqual([
      ["Sub Total", "4,025.39"],
      ["VAT (12%)", "431.29"],
      ["Service (2%)", "(-) 71.88"],
      ["Total", "PHP3,953.51"],
      ["Balance Due", "PHP3,953.51"],
    ]);
    expect(rows[0]!.note).toBe("(Tax Inclusive)");
  });

  it("takes the payments off a paid bill (6131)", () => {
    const rows = billTotals({
      sub_total: "502025.00",
      withholding: [{ name: "Goods", percentage: 1, amount: 5020.25 }],
      total: "497004.75",
      payment_made: 497004.75,
      balance: "0.00",
    });
    expect(rows.find((r) => r.label === "Payments Made")?.value).toBe("(-) 497,004.75");
    expect(rows.at(-1)).toMatchObject({ label: "Balance Due", value: "PHP0.00" });
  });

  it("prints quantities and figures in Zoho's form", () => {
    expect(quantity("1980.6700")).toBe("1,980.670");
    expect(quantity("1.0000")).toBe("1.00");
    expect(quantity(null)).toBe("");
    expect(figure("3765.55")).toBe("3,765.55");
  });
});

describe("Zoho's Sort by menu", () => {
  it("lists Zoho's nine choices for bills, created time first", () => {
    const bills = moduleDef("bills")!;
    expect(sortChoices(bills).map((s) => s.label)).toEqual([
      "Created Time",
      "Date",
      "Transaction Posting Date",
      "Bill#",
      "Vendor Name",
      "Due Date",
      "Amount",
      "Balance Due",
      "Last Modified Time",
    ]);
    expect(bills.defaultSort).toBe("-created_time");
    expect(sortChoices(moduleDef("vendors")!).length).toBeGreaterThan(2);
  });
});
