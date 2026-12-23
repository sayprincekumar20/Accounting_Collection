import { describe, expect, it } from "vitest";
import {
  dueDate, emptyBill, fromSaved, manilaToday, newLine, num, payload, problems, sums,
  type BillDraft, type FormOptions, type SavedForm,
} from "../src/lib/purchases-bill-form"; // prettier-ignore

const O: FormOptions = {
  currency: "PHP",
  branches: [{ id: "LOC1", name: "Rare Global Food Trading Corp." }],
  custom_fields: [{ index: "1", label: "For Validation" }],
  tds_taxes: [{ id: "TDS2", name: "Service", percentage: 2 }],
  tags: [{ id: "T1", name: "Segment", required: true, options: [{ id: "O1", name: "B2B" }] }],
  accounts: [{ id: 5, name: "Delivery expense", code: "7002-03", type: "expense" }],
  taxes: [{ id: 9, name: "VAT", percentage: "12.000000" }],
  payment_terms: [
    { days: 0, label: "Due on Receipt" },
    { days: 30, label: "Net 30" },
  ],
};
const vendor = { id: 3, name: "Acme", currency: "PHP", payment_terms: 30, payment_terms_label: "Net 30", address: [] }; // prettier-ignore
const line = (over = {}) => ({ ...newLine(), description: "Freight", account_id: 5, tax_id: 9, tds_tax_id: "TDS2", tags: { T1: "O1" }, ...over }); // prettier-ignore
const bill = (over: Partial<BillDraft> = {}): BillDraft => ({
  ...emptyBill(O, "2026-12-23"),
  vendor,
  bill_number: " 0255 ",
  date: "2026-12-20",
  due_date: "2027-01-19",
  lines: [line({ rate: "3,765.55" }), line({ rate: "259.84" })],
  ...over,
});

describe("sums", () => {
  it("match Zoho's own figures on bill 106647-A (tax inclusive, 2% withholding)", () => {
    expect(sums(bill({ is_inclusive_tax: true }), O)).toEqual({
      subTotal: 4025.39,
      taxes: [{ label: "VAT [12%]", amount: 431.29 }],
      tds: 71.88,
      total: 3953.51,
    });
  });
  it("add the tax when the amounts are without it, and the adjustment", () => {
    const s = sums(bill({ lines: [line({ rate: "100", quantity: "2" })], adjustment: "-0.50" }), O);
    expect(s).toEqual({
      subTotal: 200,
      taxes: [{ label: "VAT [12%]", amount: 24 }],
      tds: 4,
      total: 219.5,
    });
  });
});

describe("due date", () => {
  it("counts the days, and understands end of month", () => {
    expect(dueDate("2026-12-20", 30, "Net 30")).toBe("2027-01-19");
    expect(dueDate("2026-12-20", 0, "Due on Receipt")).toBe("2026-12-20");
    expect(dueDate("2026-12-20", -2, "Due end of the month")).toBe("2026-12-31");
    expect(dueDate("2027-01-31", -3, "Due end of next month")).toBe("2027-02-28");
  });
  it("leaves the typed date alone for a term it cannot count", () => {
    expect(dueDate("2026-12-20", -5, "Special")).toBeNull();
    expect(dueDate("", 30, "Net 30")).toBeNull();
  });
});

describe("checks before saving", () => {
  it("a complete bill has none", () => expect(problems(bill(), O)).toEqual([]));
  it("an empty form names every required field", () => {
    expect(problems(emptyBill(O, "2026-12-23"), O)).toEqual([
      "Select a vendor.",
      "Enter the bill number.",
      "Enter the bill date.",
      "Enter the due date.",
      "Add at least one line.",
    ]);
  });
  it("names the line that is wrong, and the mandatory tag", () => {
    const b = bill({ lines: [line(), line({ account_id: null, quantity: "0", rate: "x", tags: {} })] }); // prettier-ignore
    expect(problems(b, O)).toEqual([
      "Line 2: select an account.",
      "Line 2: the quantity must be more than 0.",
      "Line 2: enter the rate.",
      "Line 2: select Segment.",
    ]);
  });
  it("sends foreign currency bills to Zoho, and catches a due date before the bill date", () => {
    expect(problems(bill({ vendor: { ...vendor, currency: "USD" } }), O)[0]).toContain("USD");
    expect(problems(bill({ due_date: "2026-12-01" }), O)).toEqual(["The due date is before the bill date."]); // prettier-ignore
  });
});

describe("what is sent", () => {
  it("has plain figures, no blank rows, the request id and the version that was open", () => {
    const p = payload(bill({ lines: [line({ rate: "3,765.55" }), newLine()] }), "req-1", "2026-12-23T10:00:00+0800"); // prettier-ignore
    expect(p.lines).toHaveLength(1);
    expect(p.lines[0]).toMatchObject({ rate: "3765.55", quantity: "1.00", account_id: 5 });
    expect(p).toMatchObject({ bill_number: "0255", adjustment: "0", request_id: "req-1" });
    expect(p.expected_modified).toBe("2026-12-23T10:00:00+0800");
    expect(Object.keys(p)).not.toContain("status");
  });
  it("a draft opened and saved without a change sends the same figures", () => {
    const f = {
      ...payload(bill(), "r", null),
      bill_id: 1, editable: true, reason: null, vendor, expected_modified: "x", adjustment: "0",
      lines: [{ ...line(), item_name: null, unit: null, line_item_id: "L1", quantity: "1980.670000", rate: "0.123456" }],
    } as unknown as SavedForm; // prettier-ignore
    const l = payload(fromSaved(f), "r2", "x").lines[0]!;
    expect([Number(l.quantity), Number(l.rate), l.line_item_id]).toEqual([1980.67, 0.123456, "L1"]);
  });
});

it("numbers and today", () => {
  expect([num("1,980.67"), num(""), num("1e5"), num("-2")]).toEqual([1980.67, null, null, -2]);
  expect(manilaToday(new Date("2026-12-23T17:30:00Z"))).toBe("2026-12-24");
});
