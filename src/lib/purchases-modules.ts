// The Purchases menu, laid out exactly like Rare Global Food's Zoho Books Purchases (Prince, 21 Dec: "I want same",
// with screenshots of every list) so the accounts team finds everything where they are used to. Same submenu order,
// same list columns, same views and status words, dates as "15 Dec 2026". Pure: tested in tests/purchases-modules.test.ts.
// The data is the Finance Hub's read-only copy of Zoho Books (rgf-purchases); records are created and changed in Zoho.

export type ColKind = "text" | "money" | "date" | "status" | "dot" | "number" | "link";
export interface Col {
  key: string;
  label: string;
  kind?: ColKind;
  sortable?: boolean;
}
/** One entry of Zoho's "Sort by" menu. */
export interface SortChoice {
  key: string;
  label: string;
}
export interface ModuleDef {
  id: string;
  label: string;
  /** "All Bills": the first entry of the view dropdown, as in Zoho. */
  allLabel: string;
  /** The words used for a status view ("Active" -> "Active Vendors"); default: the status itself. */
  viewSuffix?: string;
  /** Zoho's views, in Zoho's order; only those with records are shown. */
  views: string[];
  /** Zoho Books web address segment, for "Open in Zoho" and "+ New". */
  zohoPath: string;
  titleKey: string;
  /** Narrow list (open record): second line. */
  listLine?: string[];
  amountKey?: string;
  cols: Col[];
  /** Zoho's "Sort by" menu; default: the sortable columns. */
  sorts?: SortChoice[];
  /** Zoho's order when the list opens ("-" = newest first); default: the service's own. */
  defaultSort?: string;
}

export function sortChoices(def: ModuleDef): SortChoice[] {
  return (
    def.sorts ?? def.cols.filter((c) => c.sortable).map((c) => ({ key: c.key, label: c.label }))
  );
}

const BRANCH: Col = { key: "branch_name", label: "Branch" };

export const PURCHASE_MODULES: ModuleDef[] = [
  {
    id: "vendors",
    label: "Vendors",
    allLabel: "All Vendors",
    viewSuffix: "Vendors",
    views: ["active", "inactive"],
    zohoPath: "vendors",
    titleKey: "contact_name",
    amountKey: "outstanding_payable_amount",
    cols: [
      { key: "contact_name", label: "Name", kind: "link", sortable: true },
      { key: "vendor_number", label: "Vendor Number" },
      { key: "company_name", label: "Company Name", sortable: true },
      { key: "email", label: "Email", sortable: true },
      { key: "phone", label: "Work Phone" },
      { key: "outstanding_payable_amount", label: "Payables (BCY)", kind: "money", sortable: true },
      {
        key: "unused_credits_payable_amount",
        label: "Unused Credits (BCY)",
        kind: "money",
        sortable: true,
      },
    ],
  },
  {
    id: "expenses",
    label: "Expenses",
    allLabel: "All Expenses",
    views: ["unbilled", "invoiced", "reimbursed", "nonbillable", "non_billable"],
    zohoPath: "expenses",
    titleKey: "account_name",
    listLine: ["date"],
    amountKey: "total",
    cols: [
      { key: "date", label: "Date", kind: "date", sortable: true },
      BRANCH,
      { key: "account_name", label: "Expense Account", kind: "link" },
      { key: "reference_number", label: "Reference#", sortable: true },
      { key: "vendor_name", label: "Vendor Name" },
      { key: "paid_through_account_name", label: "Paid Through" },
      { key: "customer_name", label: "Customer Name", sortable: true },
      { key: "status", label: "Status", kind: "status", sortable: true },
      { key: "total", label: "Amount", kind: "money", sortable: true },
    ],
  },
  {
    id: "recurring_expenses",
    label: "Recurring Expenses",
    allLabel: "All Profiles",
    views: ["active", "stopped", "expired"],
    zohoPath: "recurringexpenses",
    titleKey: "recurrence_name",
    listLine: ["next_date"],
    amountKey: "amount",
    cols: [
      { key: "recurrence_name", label: "Profile Name", kind: "link", sortable: true },
      BRANCH,
      { key: "account_name", label: "Expense Account" },
      { key: "vendor_name", label: "Vendor Name" },
      { key: "recurrence_frequency", label: "Frequency" },
      { key: "last_created_date", label: "Last Expense Date", kind: "date", sortable: true },
      { key: "next_date", label: "Next Expense Date", kind: "date", sortable: true },
      { key: "status", label: "Status", kind: "status", sortable: true },
      { key: "amount", label: "Amount", kind: "money", sortable: true },
    ],
  },
  {
    id: "purchase_orders",
    label: "Purchase Orders",
    allLabel: "All Purchase Orders",
    views: [
      "draft",
      "pending_approval",
      "approved",
      "issued",
      "partially_received",
      "received",
      "partially_billed",
      "billed",
      "closed",
      "cancelled",
    ],
    zohoPath: "purchaseorders",
    titleKey: "purchaseorder_number",
    listLine: ["purchaseorder_number", "date"],
    amountKey: "total",
    cols: [
      { key: "date", label: "Date", kind: "date", sortable: true },
      BRANCH,
      { key: "purchaseorder_number", label: "Purchase Order#", kind: "link", sortable: true },
      { key: "reference_number", label: "Reference#", sortable: true },
      { key: "vendor_name", label: "Vendor Name" },
      { key: "status", label: "Status", kind: "status", sortable: true },
      { key: "received", label: "Received", kind: "dot" },
      { key: "billed", label: "Billed", kind: "dot" },
      { key: "total", label: "Amount", kind: "money", sortable: true },
      { key: "delivery_date", label: "Delivery Date", kind: "date", sortable: true },
    ],
  },
  {
    id: "purchase_receives",
    label: "Purchase Receives",
    allLabel: "All Purchase Receives",
    views: ["received", "in_transit"],
    zohoPath: "purchasereceives",
    titleKey: "purchasereceive_number",
    listLine: ["purchasereceive_number", "purchaseorder_number"],
    amountKey: "quantity_total",
    cols: [
      { key: "date", label: "Date", kind: "date", sortable: true },
      { key: "purchasereceive_number", label: "Purchase Receive#", kind: "link", sortable: true },
      { key: "purchaseorder_number", label: "Purchase Order#", sortable: true },
      { key: "vendor_name", label: "Vendor Name" },
      { key: "status", label: "Status", kind: "status", sortable: true },
      { key: "billed", label: "Billed", kind: "dot" },
      { key: "quantity_total", label: "Quantity", kind: "number", sortable: true },
    ],
  },
  {
    id: "bills",
    label: "Bills",
    allLabel: "All Bills",
    views: [
      "draft",
      "pending_approval",
      "open",
      "overdue",
      "unpaid",
      "partially_paid",
      "paid",
      "void",
    ],
    zohoPath: "bills",
    titleKey: "bill_number",
    listLine: ["bill_number", "date", "transaction_posting_date"],
    defaultSort: "-created_time",
    sorts: [
      { key: "created_time", label: "Created Time" },
      { key: "date", label: "Date" },
      { key: "transaction_posting_date", label: "Transaction Posting Date" },
      { key: "bill_number", label: "Bill#" },
      { key: "vendor_name", label: "Vendor Name" },
      { key: "due_date", label: "Due Date" },
      { key: "total", label: "Amount" },
      { key: "balance", label: "Balance Due" },
      { key: "zoho_last_modified", label: "Last Modified Time" },
    ],
    amountKey: "total",
    cols: [
      { key: "date", label: "Date", kind: "date", sortable: true },
      {
        key: "transaction_posting_date",
        label: "Transaction Posting Date",
        kind: "date",
        sortable: true,
      },
      BRANCH,
      { key: "bill_number", label: "Bill#", kind: "link", sortable: true },
      { key: "reference_number", label: "Reference Number", sortable: true },
      { key: "vendor_name", label: "Vendor Name" },
      { key: "status", label: "Status", kind: "status", sortable: true },
      { key: "due_date", label: "Due Date", kind: "date", sortable: true },
      { key: "total", label: "Amount", kind: "money", sortable: true },
      { key: "balance", label: "Balance Due", kind: "money", sortable: true },
    ],
  },
  {
    id: "recurring_bills",
    label: "Recurring Bills",
    allLabel: "All Recurring Bills",
    views: ["active", "stopped", "expired"],
    zohoPath: "recurringbills",
    titleKey: "recurrence_name",
    listLine: ["next_date"],
    amountKey: "total",
    cols: [
      { key: "vendor_name", label: "Vendor Name" },
      BRANCH,
      { key: "recurrence_name", label: "Profile Name", kind: "link", sortable: true },
      { key: "recurrence_frequency", label: "Frequency" },
      { key: "last_created_date", label: "Last Bill Date", kind: "date", sortable: true },
      { key: "next_date", label: "Next Bill Date", kind: "date", sortable: true },
      { key: "status", label: "Status", kind: "status", sortable: true },
      { key: "total", label: "Amount", kind: "money", sortable: true },
    ],
  },
  {
    id: "vendor_payments",
    label: "Payments Made",
    allLabel: "All Payments",
    views: [],
    zohoPath: "paymentsmade",
    titleKey: "payment_number",
    listLine: ["date", "payment_mode"],
    amountKey: "amount",
    cols: [
      { key: "date", label: "Date", kind: "date", sortable: true },
      BRANCH,
      { key: "payment_number", label: "Payment #", kind: "link", sortable: true },
      { key: "reference_number", label: "Reference#", sortable: true },
      { key: "vendor_name", label: "Vendor Name" },
      { key: "bill_numbers", label: "Bill#" },
      { key: "payment_mode", label: "Mode", sortable: true },
      { key: "status", label: "Status", kind: "status" },
      { key: "amount", label: "Amount", kind: "money", sortable: true },
      { key: "unused_amount", label: "Unused Amount", kind: "money", sortable: true },
    ],
  },
  {
    id: "vendor_credits",
    label: "Vendor Credits",
    allLabel: "All Vendor Credits",
    views: ["draft", "open", "closed", "void"],
    zohoPath: "vendorcredits",
    titleKey: "vendor_credit_number",
    listLine: ["vendor_credit_number", "date"],
    amountKey: "total",
    cols: [
      { key: "date", label: "Date", kind: "date", sortable: true },
      BRANCH,
      { key: "vendor_credit_number", label: "Credit Note#", kind: "link", sortable: true },
      { key: "reference_number", label: "Reference Number", sortable: true },
      { key: "vendor_name", label: "Vendor Name" },
      { key: "status", label: "Status", kind: "status", sortable: true },
      { key: "total", label: "Amount", kind: "money", sortable: true },
      { key: "balance", label: "Balance", kind: "money", sortable: true },
    ],
  },
];

export const moduleDef = (id: string): ModuleDef | undefined =>
  PURCHASE_MODULES.find((m) => m.id === id);

/** Zoho's own words for statuses ("partially_paid" -> "Partially Paid"). */
const STATUS_WORDS: Record<string, string> = {
  nonbillable: "Non-Billable",
  non_billable: "Non-Billable",
  in_transit: "In Transit",
};
export function statusLabel(s: string | null | undefined): string {
  if (!s) return "";
  return (
    STATUS_WORDS[s] ??
    s
      .split("_")
      .map((w) => (w ? w[0]!.toUpperCase() + w.slice(1) : w))
      .join(" ")
  );
}

/** What Zoho prints in the status column: "Overdue by 6 days" for a bill past its due date. */
export function statusText(s: string | null | undefined, overdueDays?: number | null): string {
  if (overdueDays && overdueDays > 0)
    return `Overdue by ${overdueDays} day${overdueDays === 1 ? "" : "s"}`;
  return statusLabel(s);
}

/** The view dropdown's words for a status: "Active Vendors", otherwise Zoho's status word. */
export function viewLabel(def: ModuleDef, s: string): string {
  return def.viewSuffix ? `${statusLabel(s)} ${def.viewSuffix}` : statusLabel(s);
}

/** Zoho's colours: blue open/issued, orange pending/overdue, green paid/active, red stopped, grey draft/void. */
export function statusTone(
  s: string | null | undefined,
  overdueDays?: number | null,
): "info" | "warn" | "ok" | "muted" | "bad" {
  if (overdueDays && overdueDays > 0) return "bad";
  switch (s) {
    case "paid":
    case "closed":
    case "billed":
    case "active":
    case "received":
    case "invoiced":
    case "approved":
      return "ok";
    case "overdue":
      return "bad";
    case "pending_approval":
    case "partially_paid":
    case "partially_billed":
    case "partially_received":
      return "warn";
    case "stopped":
    case "cancelled":
      return "bad";
    case "draft":
    case "void":
    case "inactive":
    case "expired":
    case "nonbillable":
    case "non_billable":
      return "muted";
    default:
      return "info";
  }
}

/** "PHP1,500.50" as Zoho shows it; another currency keeps its own symbol ("$120.00"). */
export function money(v: string | number | null | undefined, symbol?: string | null): string {
  if (v === null || v === undefined || v === "") return "";
  const n = Number(v);
  if (!Number.isFinite(n)) return "";
  const amount = n.toLocaleString("en-PH", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
  const sym = symbol && symbol !== "PHP" && symbol !== "₱" ? symbol : "PHP";
  return `${sym}${amount}`;
}

const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
/** "15 Dec 2026", the way this Zoho organisation shows dates. */
export function zDate(iso: string | null | undefined): string {
  if (!iso) return "";
  const m = /^(\d{4})-(\d{2})-(\d{2})/.exec(iso);
  if (!m) return "";
  return `${m[3]} ${MONTHS[Number(m[2]) - 1] ?? ""} ${m[1]}`;
}

/** "Monthly", "Weekly", "Every 2 Months": Zoho's frequency words. */
export function frequency(
  every: number | null | undefined,
  unit: string | null | undefined,
): string {
  if (!unit) return "";
  const base = unit.toLowerCase().replace(/s$/, "");
  const single: Record<string, string> = {
    day: "Daily",
    week: "Weekly",
    month: "Monthly",
    year: "Yearly",
  };
  if (!every || every === 1) return single[base] ?? statusLabel(base);
  return `Every ${every} ${statusLabel(base)}s`;
}

const ZOHO_APP = "https://balances.rareglobalfood.com/app#";
/** The same record in Zoho Books (where it is still created and changed). */
export function zohoLink(def: ModuleDef, zohoId: string | null | undefined): string | null {
  return zohoId && /^[\w-]{1,40}$/.test(zohoId) ? `${ZOHO_APP}/${def.zohoPath}/${zohoId}` : null;
}

/** Zoho's own "New" form for this module (records are still created in Zoho). */
export const zohoNewLink = (def: ModuleDef) => `${ZOHO_APP}/${def.zohoPath}/new`;

/** A scheduled run (nightly catch-up / weekly check) that stopped, as the Purchases service reports it. */
export interface ScheduleAttention {
  module: string;
  kind: "nightly" | "weekly";
  status: "paused" | "failed";
  budget: boolean;
  error?: string | null;
}

const OTHER_LABELS: Record<string, string> = {
  items: "Items",
  accounts: "Chart of Accounts",
  taxes: "Taxes",
  payment_terms: "Payment Terms",
  currencies: "Currencies",
};

export function moduleName(id: string): string {
  return PURCHASE_MODULES.find((m) => m.id === id)?.label ?? OTHER_LABELS[id] ?? id;
}

/** The banner text for stopped scheduled runs, or null when there is nothing to say. Pure: unit-tested. */
export function scheduleNotice(
  attention: ScheduleAttention[] | null | undefined,
): { tone: "warning" | "danger"; text: string } | null {
  if (!attention?.length) return null;
  const paused = attention.filter((a) => a.status === "paused" || a.budget);
  const failed = attention.filter((a) => !(a.status === "paused" || a.budget));
  const names = (xs: ScheduleAttention[]) => xs.map((a) => moduleName(a.module)).join(", ");
  const parts: string[] = [];
  if (paused.length) {
    parts.push(
      `Zoho catch-up paused for ${names(paused)}: today's Zoho budget was used up. It continues tonight from where it stopped.`,
    );
  }
  if (failed.length) {
    const reason = failed[0]?.error;
    const first = reason ? ` (${reason})` : "";
    parts.push(
      `Zoho catch-up failed for ${names(failed)}${first}. It tries again tonight; webhooks still keep records up to date.`,
    );
  }
  return { tone: failed.length ? "danger" : "warning", text: parts.join(" ") };
}

/** One cell of a list as plain text for a CSV export: amounts as plain numbers (no symbol), dates as 2026-11-20. */
export function csvValue(col: Col, row: Record<string, unknown>): string {
  const v = row[col.key];
  const s = v === null || v === undefined ? "" : String(v);
  switch (col.kind) {
    case "money":
    case "number": {
      if (s === "") return "";
      const n = Number(s);
      return Number.isFinite(n) ? n.toFixed(2) : "";
    }
    case "date":
      return /^\d{4}-\d{2}-\d{2}/.exec(s)?.[0] ?? "";
    case "status":
      return statusText(s, typeof row["overdue_days"] === "number" ? row["overdue_days"] : null);
    case "dot":
      return v ? "Yes" : "No";
    default:
      if (col.key === "recurrence_frequency")
        return frequency(Number(row["repeat_every"]) || null, s);
      return s;
  }
}

function csvCell(text: string, kind: ColKind | undefined): string {
  // A text cell starting with = + - @ would run as a formula in Excel: keep it as text.
  const safe = kind !== "money" && kind !== "number" && /^[=+\-@]/.test(text) ? `'${text}` : text;
  return /[",\r\n]/.test(safe) ? `"${safe.replace(/"/g, '""')}"` : safe;
}

/** The list as CSV with Zoho's column names, ready for Excel (with a byte-order mark so ₱ and ñ show). */
export function listCsv(def: ModuleDef, rows: Record<string, unknown>[]): string {
  const cols = def.cols;
  const lines = [cols.map((c) => csvCell(c.label, "text")).join(",")];
  for (const r of rows) lines.push(cols.map((c) => csvCell(csvValue(c, r), c.kind)).join(","));
  return "\uFEFF" + lines.join("\r\n") + "\r\n";
}

export interface HistoryEvent {
  at: string;
  what: string;
  by?: string | null;
}
/** One audit line of a bill saved from the Finance Hub. */
export interface HubEvent {
  at: string;
  by: string;
  action: string;
  changes: { field: string; from: unknown; to: unknown }[];
}

const HUB_ACTION: Record<string, string> = {
  "bill.create.saved": "Bill created as a draft from the Finance Hub",
  "bill.create.not_draft": "Bill created from the Finance Hub, but Zoho did not keep it a draft",
  "bill.edit.saved": "Draft edited from the Finance Hub",
  "bill.edit.refused": "Edit from the Finance Hub was not saved",
  "bill.edit.not_sent": "Edit from the Finance Hub was not saved",
  "bill.edit.unclear": "Edit from the Finance Hub: no clear answer from Zoho",
};

/** In words, in Manila time like Zoho's own lines: "Draft edited from the Finance Hub: Notes, Line 1: Rate". */
export function hubEvent(e: HubEvent): HistoryEvent {
  const d = new Date(e.at);
  const at = Number.isNaN(d.getTime())
    ? e.at
    : `${new Date(d.getTime() + 8 * 3600_000).toISOString().slice(0, 19)}+08:00`;
  const fields = e.action === "bill.edit.saved" ? e.changes.map((c) => c.field) : [];
  return {
    at,
    by: e.by,
    what: `${HUB_ACTION[e.action] ?? e.action}${fields.length ? `: ${fields.join(", ")}` : ""}`,
  };
}
