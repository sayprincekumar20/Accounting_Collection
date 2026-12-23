import { describe, expect, it } from "vitest";
import {
  listCsv,
  scheduleNotice,
  frequency,
  money,
  moduleDef,
  PURCHASE_MODULES,
  statusLabel,
  statusText,
  statusTone,
  viewLabel,
  zDate,
  zohoLink,
  zohoNewLink,
} from "../src/lib/purchases-modules";

const labels = (id: string) => moduleDef(id)!.cols.map((c) => c.label);

describe("Purchases menu, the same as Rare Global Food's Zoho Books", () => {
  it("has Zoho's nine submenu items in Zoho's order", () => {
    expect(PURCHASE_MODULES.map((m) => m.label)).toEqual([
      "Vendors",
      "Expenses",
      "Recurring Expenses",
      "Purchase Orders",
      "Purchase Receives",
      "Bills",
      "Recurring Bills",
      "Payments Made",
      "Vendor Credits",
    ]);
  });

  it("every list has exactly Zoho's columns", () => {
    expect(labels("vendors")).toEqual([
      "Name",
      "Vendor Number",
      "Company Name",
      "Email",
      "Work Phone",
      "Payables (BCY)",
      "Unused Credits (BCY)",
    ]);
    expect(labels("expenses")).toEqual([
      "Date",
      "Branch",
      "Expense Account",
      "Reference#",
      "Vendor Name",
      "Paid Through",
      "Customer Name",
      "Status",
      "Amount",
    ]);
    expect(labels("recurring_expenses")).toEqual([
      "Profile Name",
      "Branch",
      "Expense Account",
      "Vendor Name",
      "Frequency",
      "Last Expense Date",
      "Next Expense Date",
      "Status",
      "Amount",
    ]);
    expect(labels("purchase_orders")).toEqual([
      "Date",
      "Branch",
      "Purchase Order#",
      "Reference#",
      "Vendor Name",
      "Status",
      "Received",
      "Billed",
      "Amount",
      "Delivery Date",
    ]);
    expect(labels("purchase_receives")).toEqual([
      "Date",
      "Purchase Receive#",
      "Purchase Order#",
      "Vendor Name",
      "Status",
      "Billed",
      "Quantity",
    ]);
    expect(labels("bills")).toEqual([
      "Date",
      "Transaction Posting Date",
      "Branch",
      "Bill#",
      "Reference Number",
      "Vendor Name",
      "Status",
      "Due Date",
      "Amount",
      "Balance Due",
    ]);
    expect(labels("recurring_bills")).toEqual([
      "Vendor Name",
      "Branch",
      "Profile Name",
      "Frequency",
      "Last Bill Date",
      "Next Bill Date",
      "Status",
      "Amount",
    ]);
    expect(labels("vendor_payments")).toEqual([
      "Date",
      "Branch",
      "Payment #",
      "Reference#",
      "Vendor Name",
      "Bill#",
      "Mode",
      "Status",
      "Amount",
      "Unused Amount",
    ]);
    expect(labels("vendor_credits")).toEqual([
      "Date",
      "Branch",
      "Credit Note#",
      "Reference Number",
      "Vendor Name",
      "Status",
      "Amount",
      "Balance",
    ]);
  });

  it("views are named like Zoho's", () => {
    expect(moduleDef("bills")!.allLabel).toBe("All Bills");
    expect(moduleDef("recurring_expenses")!.allLabel).toBe("All Profiles");
    expect(viewLabel(moduleDef("vendors")!, "active")).toBe("Active Vendors");
    expect(viewLabel(moduleDef("bills")!, "pending_approval")).toBe("Pending Approval");
  });

  it("unknown modules are not modules", () => {
    expect(moduleDef("invoices")).toBeUndefined();
  });
});

describe("formats, as Zoho shows them", () => {
  it("amounts: PHP by default, the record's own currency otherwise", () => {
    expect(money("1500.5")).toBe("PHP1,500.50");
    expect(money("0")).toBe("PHP0.00");
    expect(money("120", "$")).toBe("$120.00");
    expect(money(null)).toBe("");
    expect(money("x")).toBe("");
  });

  it("dates read 15 Dec 2026", () => {
    expect(zDate("2026-12-15")).toBe("15 Dec 2026");
    expect(zDate("2027-01-03T08:40:00+00:00")).toBe("03 Jan 2027");
    expect(zDate(null)).toBe("");
  });

  it("statuses use Zoho's words and colours, overdue bills say by how many days", () => {
    expect(statusLabel("partially_paid")).toBe("Partially Paid");
    expect(statusLabel("pending_approval")).toBe("Pending Approval");
    expect(statusLabel("non_billable")).toBe("Non-Billable");
    expect(statusText("open", 6)).toBe("Overdue by 6 days");
    expect(statusText("open", 1)).toBe("Overdue by 1 day");
    expect(statusText("open", null)).toBe("Open");
    expect(statusTone("pending_approval")).toBe("warn");
    expect(statusTone("stopped")).toBe("bad");
    expect(statusTone("active")).toBe("ok");
    expect(statusTone("expired")).toBe("muted");
    expect(statusTone("open", 6)).toBe("bad");
  });

  it("frequencies read like Zoho's", () => {
    expect(frequency(1, "months")).toBe("Monthly");
    expect(frequency(null, "weeks")).toBe("Weekly");
    expect(frequency(2, "months")).toBe("Every 2 Months");
    expect(frequency(null, "")).toBe("");
  });

  it("Open in Zoho and New go to the same place in Zoho, and only for a clean id", () => {
    expect(zohoLink(moduleDef("bills")!, "4489499000294372833")).toBe(
      "https://balances.rareglobalfood.com/app#/bills/4489499000294372833",
    );
    expect(zohoLink(moduleDef("vendor_payments")!, "1")).toContain("/paymentsmade/1");
    expect(zohoLink(moduleDef("bills")!, "1/../x")).toBeNull();
    expect(zohoNewLink(moduleDef("purchase_receives")!)).toBe(
      "https://balances.rareglobalfood.com/app#/purchasereceives/new",
    );
  });
});

describe("scheduleNotice", () => {
  it("says nothing when no scheduled run stopped", () => {
    expect(scheduleNotice([])).toBeNull();
    expect(scheduleNotice(undefined)).toBeNull();
  });

  it("names the modules paused by the Zoho budget, in Zoho's words, and says it continues tonight", () => {
    const n = scheduleNotice([
      { module: "bills", kind: "nightly", status: "paused", budget: true },
      { module: "vendor_payments", kind: "nightly", status: "paused", budget: true },
    ]);
    expect(n?.tone).toBe("warning");
    expect(n?.text).toContain("paused for Bills, Payments Made");
    expect(n?.text).toContain("continues tonight from where it stopped");
  });

  it("shows a failure in red with its reason", () => {
    const n = scheduleNotice([
      {
        module: "items",
        kind: "weekly",
        status: "failed",
        budget: false,
        error: "Zoho answered 500 for items",
      },
    ]);
    expect(n?.tone).toBe("danger");
    expect(n?.text).toContain("failed for Items (Zoho answered 500 for items)");
  });
});

describe("listCsv", () => {
  const bills = moduleDef("bills")!;
  it("has Zoho's column names and plain values Excel can read", () => {
    const csv = listCsv(bills, [
      {
        date: "2026-11-20",
        bill_number: "106647-A",
        vendor_name: 'Redgold "Forwarder", Inc.',
        status: "overdue",
        overdue_days: 3,
        due_date: "2026-12-20",
        total: "3953.51",
        balance: "3953.51",
        branch_name: "Rare Global Food Trading Corp.",
      },
    ]);
    expect(csv.startsWith("\uFEFF")).toBe(true);
    const [head, row] = csv.slice(1).split("\r\n");
    expect(head).toBe(bills.cols.map((c) => c.label).join(","));
    expect(row).toContain("2026-11-20");
    expect(row).toContain('"Redgold ""Forwarder"", Inc."');
    expect(row).toContain("Overdue by 3 days");
    expect(row).toContain("3953.51");
    expect(row).not.toContain("PHP");
  });

  it("keeps a text cell that looks like a formula as text", () => {
    const vendors = moduleDef("vendors")!;
    const col = vendors.cols.find((c) => !c.kind || c.kind === "text" || c.kind === "link")!;
    const csv = listCsv(vendors, [{ [col.key]: "=HYPERLINK(1)" }]);
    expect(csv).toContain("'=HYPERLINK(1)");
  });
});

it("an audit line reads like Zoho's history, in Manila time", async () => {
  const { hubEvent } = await import("../src/lib/purchases-modules");
  const e = { at: "2026-12-23T04:05:00+00:00", by: "Maria Santos", action: "bill.edit.saved", changes: [{ field: "Notes", from: "a", to: "b" }] }; // prettier-ignore
  expect(hubEvent(e)).toEqual({
    at: "2026-12-23T12:05:00+08:00",
    by: "Maria Santos",
    what: "Draft edited from the Finance Hub: Notes",
  });
});
