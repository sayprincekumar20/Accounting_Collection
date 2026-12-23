// The New Bill / Edit Bill form without its looks: what is in it, its sums, its checks. Pure: tested in
// tests/purchases-bill-form.test.ts. The sums are a preview; the figures that count are the ones Zoho Books saves.

export interface VendorPick {
  id: number;
  name: string;
  currency: string;
  payment_terms: number | null;
  payment_terms_label: string | null;
  address: string[];
}
export interface ItemPick {
  id: number;
  name: string;
  sku: string | null;
  unit: string | null;
  description: string;
  rate: string | null;
  account_id: number | null;
  tax_id: number | null;
}
export interface Tag {
  id: string;
  name: string;
  required: boolean;
  options: { id: string; name: string }[];
}
export interface FormOptions {
  currency: string;
  branches: { id: string; name: string }[];
  custom_fields: { index: string; label: string }[];
  tds_taxes: { id: string; name: string; percentage: number | string | null }[];
  tags: Tag[];
  accounts: { id: number; name: string; code: string | null; type: string | null }[];
  taxes: { id: number; name: string; percentage: string }[];
  payment_terms: { days: number | null; label: string }[];
}
export interface Line {
  /** Only for React. */
  key: string;
  line_item_id: string | null;
  item_id: number | null;
  item_name: string;
  unit: string;
  description: string;
  account_id: number | null;
  quantity: string;
  rate: string;
  tax_id: number | null;
  tds_tax_id: string | null;
  tags: Record<string, string>;
}
export interface BillDraft {
  vendor: VendorPick | null;
  branch_id: string;
  bill_number: string;
  reference_number: string;
  date: string;
  posting_date: string;
  due_date: string;
  /** null: "Custom", the due date was typed. */
  payment_terms: number | null;
  payment_terms_label: string;
  is_inclusive_tax: boolean;
  adjustment: string;
  adjustment_description: string;
  notes: string;
  custom_fields: Record<string, boolean>;
  lines: Line[];
}

/** Today in Manila, whatever the computer's clock zone is. */
export const manilaToday = (now = new Date()) =>
  new Intl.DateTimeFormat("en-CA", { timeZone: "Asia/Manila" }).format(now);

let counter = 0;
export const newLine = (): Line => ({
  key: `n${++counter}`,
  line_item_id: null,
  item_id: null,
  item_name: "",
  unit: "",
  description: "",
  account_id: null,
  quantity: "1.00",
  rate: "0.00",
  tax_id: null,
  tds_tax_id: null,
  tags: {},
});

export const emptyBill = (o: FormOptions, today = manilaToday()): BillDraft => ({
  vendor: null,
  branch_id: o.branches[0]?.id ?? "",
  bill_number: "",
  reference_number: "",
  date: "",
  posting_date: today,
  due_date: "",
  payment_terms: 0,
  payment_terms_label: o.payment_terms.find((t) => t.days === 0)?.label ?? "Due on Receipt",
  is_inclusive_tax: false,
  adjustment: "",
  adjustment_description: "Adjustment",
  notes: "",
  custom_fields: Object.fromEntries(o.custom_fields.map((f) => [f.index, false])),
  lines: [newLine()],
});

/** The due date for a term, or null when the term says nothing we can count (then the typed date stays). */
export function dueDate(date: string, days: number | null, label: string): string | null {
  const d = /^\d{4}-\d{2}-\d{2}$/.test(date) ? new Date(`${date}T00:00:00Z`) : null;
  if (!d || Number.isNaN(d.getTime())) return null;
  const out = (x: Date) => x.toISOString().slice(0, 10);
  if (/end of (the )?next month/i.test(label))
    return out(new Date(Date.UTC(d.getUTCFullYear(), d.getUTCMonth() + 2, 0)));
  if (/end of (the )?month/i.test(label))
    return out(new Date(Date.UTC(d.getUTCFullYear(), d.getUTCMonth() + 1, 0)));
  if (days === null || days < 0) return null;
  d.setUTCDate(d.getUTCDate() + days);
  return out(d);
}

/** A typed figure ("1,980.67") as a number; null when it is not one. */
export function num(v: string): number | null {
  const s = v.replace(/,/g, "").trim();
  return /^-?(\d+\.?\d*|\.\d+)$/.test(s) ? Number(s) : null;
}
const cents = (n: number) => (Math.sign(n) * Math.round(Math.abs(n) * 100 + 1e-7)) / 100;

export const lineAmount = (l: Line) => cents((num(l.quantity) ?? 0) * (num(l.rate) ?? 0));

export interface Sums {
  subTotal: number;
  taxes: { label: string; amount: number }[];
  tds: number;
  total: number;
}

/** Checked against a real bill (106647-A): withholding is taken on the amount without VAT, then off the total. */
export function sums(b: BillDraft, o: FormOptions): Sums {
  const net = new Map<number, number>();
  const gross = new Map<number, number>();
  const held = new Map<string, number>();
  let subTotal = 0;
  for (const l of b.lines) {
    const amount = lineAmount(l);
    subTotal += amount;
    const pct = Number(o.taxes.find((t) => t.id === l.tax_id)?.percentage ?? 0);
    const base = b.is_inclusive_tax ? amount / (1 + pct / 100) : amount;
    if (l.tax_id !== null) {
      net.set(l.tax_id, (net.get(l.tax_id) ?? 0) + base);
      gross.set(l.tax_id, (gross.get(l.tax_id) ?? 0) + amount);
    }
    if (l.tds_tax_id) held.set(l.tds_tax_id, (held.get(l.tds_tax_id) ?? 0) + base);
  }
  const taxes = [...net].map(([id, base]) => {
    const t = o.taxes.find((x) => x.id === id);
    const pct = Number(t?.percentage ?? 0);
    const amount = b.is_inclusive_tax ? (gross.get(id) ?? 0) - base : (base * pct) / 100;
    return { label: `${t?.name ?? "Tax"} [${pct}%]`, amount: cents(amount) };
  });
  const tds = [...held].reduce((sum, [id, base]) => {
    const pct = Number(o.tds_taxes.find((x) => x.id === id)?.percentage ?? 0);
    return sum + cents((base * pct) / 100);
  }, 0);
  const added = b.is_inclusive_tax ? 0 : taxes.reduce((s, t) => s + t.amount, 0);
  return {
    subTotal: cents(subTotal),
    taxes,
    tds: cents(tds),
    total: cents(subTotal + added - tds + (num(b.adjustment) ?? 0)),
  };
}

/** A row nobody typed in: left out when saving, as Zoho does. */
export const isBlank = (l: Line) =>
  !l.line_item_id &&
  l.item_id === null &&
  !l.description.trim() &&
  l.account_id === null &&
  !num(l.rate);

/** What must be corrected before saving, in the order of the form. */
export function problems(b: BillDraft, o: FormOptions): string[] {
  const out: string[] = [];
  if (!b.vendor) out.push("Select a vendor.");
  else if (b.vendor.currency !== o.currency)
    out.push(`${b.vendor.name} is billed in ${b.vendor.currency}. Create this bill in Zoho Books.`);
  if (!b.branch_id) out.push("Select a branch.");
  if (!b.bill_number.trim()) out.push("Enter the bill number.");
  if (!b.date) out.push("Enter the bill date.");
  if (!b.posting_date) out.push("Enter the transaction posting date.");
  if (!b.due_date) out.push("Enter the due date.");
  else if (b.date && b.due_date < b.date) out.push("The due date is before the bill date.");
  if (b.adjustment.trim() && num(b.adjustment) === null)
    out.push("The adjustment is not a number.");
  const lines = b.lines.filter((l) => !isBlank(l));
  if (!lines.length) out.push("Add at least one line.");
  lines.forEach((l, i) => {
    const row = `Line ${i + 1}: `;
    if (l.item_id === null && !l.description.trim() && !l.line_item_id)
      out.push(`${row}select an item or type a description.`);
    if (l.account_id === null) out.push(`${row}select an account.`);
    const q = num(l.quantity);
    if (q === null || q <= 0) out.push(`${row}the quantity must be more than 0.`);
    const r = num(l.rate);
    if (r === null || r < 0) out.push(`${row}enter the rate.`);
    for (const t of o.tags) if (t.required && !l.tags[t.id]) out.push(`${row}select ${t.name}.`);
  });
  return out;
}

const plain = (v: string) => v.replace(/,/g, "").trim();

/** The JSON for the save route (rgf-purchases app/bill_form.py BillForm). */
export function payload(b: BillDraft, requestId: string, expectedModified: string | null) {
  return {
    request_id: requestId,
    expected_modified: expectedModified,
    vendor_id: b.vendor?.id ?? null,
    branch_id: b.branch_id,
    bill_number: b.bill_number.trim(),
    reference_number: b.reference_number.trim(),
    date: b.date,
    posting_date: b.posting_date,
    due_date: b.due_date,
    payment_terms: b.payment_terms,
    payment_terms_label: b.payment_terms === null ? "" : b.payment_terms_label,
    is_inclusive_tax: b.is_inclusive_tax,
    adjustment: plain(b.adjustment) || "0",
    adjustment_description: b.adjustment_description.trim(),
    notes: b.notes,
    custom_fields: b.custom_fields,
    lines: b.lines
      .filter((l) => !isBlank(l))
      .map((l) => ({
        line_item_id: l.line_item_id,
        item_id: l.item_id,
        description: l.description,
        account_id: l.account_id,
        quantity: plain(l.quantity),
        rate: plain(l.rate),
        tax_id: l.tax_id,
        tds_tax_id: l.tds_tax_id,
        tags: l.tags,
      })),
  };
}

/** What the service answers for a draft (GET /bills/{id}/form). */
export interface SavedForm extends Omit<BillDraft, "vendor" | "lines"> {
  bill_id: number;
  editable: boolean;
  reason: string | null;
  expected_modified: string | null;
  vendor: VendorPick | null;
  lines: (Omit<Line, "key" | "item_name" | "unit"> & {
    item_name: string | null;
    unit: string | null;
  })[];
}

const twoDecimals = (v: string) => {
  const n = Number(v);
  return Number.isFinite(n) && n === cents(n) ? n.toFixed(2) : v;
};

export function fromSaved(f: SavedForm): BillDraft {
  return {
    vendor: f.vendor,
    branch_id: f.branch_id,
    bill_number: f.bill_number,
    reference_number: f.reference_number,
    date: f.date ?? "",
    posting_date: f.posting_date ?? "",
    due_date: f.due_date ?? "",
    payment_terms: f.payment_terms,
    payment_terms_label: f.payment_terms_label,
    is_inclusive_tax: f.is_inclusive_tax,
    adjustment: Number(f.adjustment) ? twoDecimals(f.adjustment) : "",
    adjustment_description: f.adjustment_description || "Adjustment",
    notes: f.notes,
    custom_fields: f.custom_fields,
    lines: f.lines.map((l) => ({
      ...l,
      key: l.line_item_id ?? `n${++counter}`,
      item_name: l.item_name ?? "",
      unit: l.unit ?? "",
      quantity: twoDecimals(l.quantity),
      rate: twoDecimals(l.rate),
    })),
  };
}
