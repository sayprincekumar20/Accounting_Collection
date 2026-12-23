// The figures on a bill as Zoho Books prints them. Pure: tested in tests/purchases-bill.test.ts.
import { money } from "@/lib/purchases-modules";

type Rec = Record<string, unknown>;
const str = (v: unknown): string => (v === null || v === undefined ? "" : String(v));

/** Zoho's plain figures inside the paper: "3,765.55", no currency. */
export function figure(v: unknown): string {
  if (v === null || v === undefined || v === "") return "";
  const n = Number(v);
  return Number.isFinite(n)
    ? n.toLocaleString("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 })
    : "";
}

/** "1.00", "1,980.670": Zoho prints weights to the gram. */
export function quantity(v: unknown): string {
  if (v === null || v === undefined || v === "") return "";
  const n = Number(v);
  if (!Number.isFinite(n)) return "";
  const digits = Number.isInteger(n) ? 2 : 3;
  return n.toLocaleString("en-US", {
    minimumFractionDigits: digits,
    maximumFractionDigits: digits,
  });
}

/** The rows under the lines, in Zoho's order and words. Pure: tested. */
export function billTotals(
  r: Rec,
): { label: string; note?: string; value: string; kind: string }[] {
  const sym = str(r["currency_symbol"]) || null;
  const list = (k: string) => (Array.isArray(r[k]) ? (r[k] as Rec[]) : []);
  const out: { label: string; note?: string; value: string; kind: string }[] = [];
  const inclusive = r["is_inclusive_tax"] === true;
  const minus = (label: string, v: unknown) => {
    if (Number(v)) out.push({ label, value: `(-) ${figure(v)}`, kind: "minus" });
  };
  out.push({
    label: "Sub Total",
    ...(inclusive ? { note: "(Tax Inclusive)" } : {}),
    value: figure(r["sub_total_shown"] ?? r["sub_total"]) || "0.00",
    kind: "row",
  });
  minus("Discount", r["discount_total"]);
  const taxes = list("taxes");
  for (const t of taxes)
    out.push({ label: str(t["name"]), value: figure(t["amount"]), kind: "row" });
  if (!taxes.length && Number(r["tax_total"]))
    out.push({ label: "Tax", value: figure(r["tax_total"]), kind: "row" });
  for (const w of list("withholding"))
    minus(`${str(w["name"])}${w["percentage"] ? ` (${str(w["percentage"])}%)` : ""}`, w["amount"]);
  if (Number(r["adjustment"]))
    out.push({
      label: str(r["adjustment_description"]) || "Adjustment",
      value: figure(r["adjustment"]),
      kind: "row",
    });
  out.push({ label: "Total", value: money(str(r["total"]), sym) || "0.00", kind: "total" });
  minus("Payments Made", r["payment_made"]);
  minus("Credits Applied", r["vendor_credits_applied"]);
  out.push({ label: "Balance Due", value: money(str(r["balance"]), sym) || "0.00", kind: "due" });
  return out;
}
