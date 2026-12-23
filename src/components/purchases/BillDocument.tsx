// A bill as Zoho Books shows it (measured on bills 6131, 106647-B, 34026, 0255 and 7815, 23 Dec 2026): the paper with
// its status ribbon, logo, addresses, dark line table and totals; then posting date, notes and custom fields.
import { Link } from "@tanstack/react-router";
import { billTotals, figure, quantity } from "@/lib/purchases-bill";
import { money, statusLabel, zDate } from "@/lib/purchases-modules";

type Rec = Record<string, unknown>;
const str = (v: unknown): string => (v === null || v === undefined ? "" : String(v));
const PDF_FONT = { fontFamily: '"Open Sans", "Source Sans Pro", Helvetica, Arial, sans-serif' };

const RIBBON: Record<string, string> = {
  paid: "#1fcd6d",
  open: "#268ddd",
  overdue: "#f89c0e",
  pending_approval: "#f89c0e",
  partially_paid: "#f89c0e",
  draft: "#94a5a6",
  void: "#6c718a",
};

function Ribbon({ status }: { status: string }) {
  const color = RIBBON[status] ?? "#94a5a6";
  return (
    <div
      className="pointer-events-none absolute -left-[5px] -top-[5px] h-[94px] w-[94px] overflow-hidden"
      aria-label={`Status: ${statusLabel(status)}`}
    >
      <span
        className="absolute left-[-38px] top-[24px] block w-[150px] -rotate-45 py-[5px] text-center text-[13px] text-white [print-color-adjust:exact]"
        style={{ backgroundColor: color }}
      >
        {statusLabel(status)}
      </span>
    </div>
  );
}

const HEAD = "bg-[#3c3d3a] px-2 py-3 font-normal text-white [print-color-adjust:exact]";

export function BillDocument({
  record: r,
  vendor,
  lines,
}: {
  record: Rec;
  vendor?: { id: number | null; name: string } | null | undefined;
  lines: Rec[];
}) {
  const sym = str(r["currency_symbol"]) || null;
  const status =
    typeof r["overdue_days"] === "number" && r["overdue_days"] > 0 ? "overdue" : str(r["status"]);
  const address = (Array.isArray(r["vendor_address"]) ? r["vendor_address"] : []) as string[];
  const fields = (Array.isArray(r["custom_fields"]) ? r["custom_fields"] : []) as {
    label: string;
    value: unknown;
  }[];
  const dates = [
    ["Order Number :", str(r["reference_number"])],
    ["Bill Date :", zDate(str(r["date"]))],
    ["DueDate :", zDate(str(r["due_date"]))],
    ["Terms :", str(r["payment_terms_label"])],
  ].filter(([, v]) => v);
  return (
    <>
      <article
        className="pur-paper relative mx-auto w-full max-w-[794px] bg-white px-5 pb-20 pt-[66px] text-[13px] leading-[19px] text-[#333] shadow-[0_0_6px_#ccc] sm:px-[53px]"
        style={PDF_FONT}
      >
        {status ? <Ribbon status={status} /> : null}
        <div className="flex items-start justify-between gap-4">
          <div className="w-[240px] max-w-[60%]">
            <img
              src="/assets/rare_global_food_logo.png"
              alt="Rare Global Food"
              className="w-full"
            />
            <p className="mt-1 w-[170px] font-bold leading-[22px]">Rare Global Food Trading Corp.</p>
            <p className="w-[165px]">Parañaque National Capital Region (Manila) 1700</p>
            {r["branch_name"] ? (
              <p className="w-[165px]">BRANCH : {str(r["branch_name"])}</p>
            ) : null}
          </div>
          <div className="pt-3 text-right">
            <p className="text-[34px] leading-[40px] text-black">Bill</p>
            <p className="mt-2 font-bold">Bill# {str(r["bill_number"])}</p>
            <p className="mt-5 text-[11px] font-bold">Balance Due</p>
            <p className="text-base font-bold">{money(str(r["balance"]), sym) || "PHP0.00"}</p>
          </div>
        </div>

        <div className="mt-10 flex flex-wrap items-start justify-between gap-6">
          <div className="w-[190px]">
            <p>Bill From</p>
            {vendor?.id ? (
              <Link
                to="/purchases/$module"
                params={{ module: "vendors" }}
                search={{ open: vendor.id }}
                className="font-bold text-[#408dfb]"
              >
                {vendor.name}
              </Link>
            ) : (
              <p className="font-bold">{vendor?.name || "—"}</p>
            )}
            {address.map((l, i) => (
              <p key={i}>{l}</p>
            ))}
          </div>
          <table className="text-right">
            <tbody>
              {dates.map(([k, v]) => (
                <tr key={k}>
                  <td className="py-1.5 pr-6 align-top">{k}</td>
                  <td className="py-1.5 text-xs">{v}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>

        <div className="mt-10 overflow-x-auto">
          <table className="w-full min-w-[500px] table-fixed text-black">
            <colgroup>
              {[7, 43, 14, 11, 11, 14].map((w, i) => (
                <col key={i} style={{ width: `${w}%` }} />
              ))}
            </colgroup>
            <thead>
              <tr>
                <th className={`${HEAD} text-center`}>#</th>
                <th className={`${HEAD} text-left`}>Item &amp; Description</th>
                <th className={`${HEAD} text-left`}>Account</th>
                <th className={`${HEAD} text-right`}>Qty</th>
                <th className={`${HEAD} text-right`}>Rate</th>
                <th className={`${HEAD} text-right`}>Amount</th>
              </tr>
            </thead>
            <tbody>
              {lines.map((l, i) => (
                <tr key={str(l["id"]) || i} className="border-b border-[#adadad] align-top">
                  <td className="px-2 py-2.5 text-center">{i + 1}</td>
                  <td className="break-words px-2 py-2.5">
                    {l["name"] ? <p>{str(l["name"])}</p> : null}
                    {l["sku"] ? (
                      <p className="text-[11px] text-[#555]">SKU : {str(l["sku"])}</p>
                    ) : null}
                    {l["description"] ? (
                      <p className="whitespace-pre-wrap text-[11px] text-[#333]">
                        {str(l["description"])}
                      </p>
                    ) : null}
                  </td>
                  <td className="break-words px-2 py-2.5">
                    {l["account_code"] ? `(${str(l["account_code"])})` : ""}
                    {str(l["account_name"])}
                  </td>
                  <td className="px-2 py-2.5 text-right">
                    {quantity(l["quantity"])}
                    {l["unit"] ? <span className="block text-[11px]">{str(l["unit"])}</span> : null}
                  </td>
                  <td className="px-2 py-2.5 text-right">{figure(l["rate"])}</td>
                  <td className="px-2 py-2.5 text-right">
                    {figure(l["amount_with_tax"] ?? l["item_total"])}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        <table className="ml-auto w-full max-w-[257px] text-right text-black">
          <tbody>
            {billTotals(r).map((t, i) => (
              <tr
                key={`${t.label}-${i}`}
                className={`${t.kind === "due" ? "bg-[#f5f4f3] [print-color-adjust:exact]" : ""} ${t.kind === "due" || t.kind === "total" ? "font-bold" : ""}`}
              >
                <td className="py-2.5 pr-2">
                  {t.label}
                  {t.note ? <span className="block text-[11px] text-[#555]">{t.note}</span> : null}
                </td>
                <td
                  className={`w-[125px] py-2.5 pr-2.5 align-top ${t.kind === "minus" ? "text-[#e0142f]" : ""}`}
                >
                  {t.value}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </article>

      <div className="mx-auto w-full max-w-[794px] space-y-6 pt-8 text-[13px] text-black print:hidden">
        {r["notes"] ? (
          <div>
            <p>Notes</p>
            <p className="whitespace-pre-wrap">{str(r["notes"])}</p>
          </div>
        ) : null}
        {r["terms"] ? (
          <div>
            <p>Terms &amp; Conditions</p>
            <p className="whitespace-pre-wrap">{str(r["terms"])}</p>
          </div>
        ) : null}
        <p>Transaction Posting Date : {zDate(str(r["transaction_posting_date"]))}</p>
      </div>
      {fields.length ? (
        <section className="mt-8 border-t border-[#ebeaf2] pt-4 text-black print:hidden">
          <h3 className="text-[15px] font-semibold">CUSTOM FIELDS</h3>
          <dl className="mt-4 space-y-3.5 text-sm">
            {fields.map((f) => (
              <div key={f.label} className="grid grid-cols-[160px_1fr]">
                <dt>{f.label}</dt>
                <dd>: &nbsp;{str(f.value)}</dd>
              </div>
            ))}
          </dl>
        </section>
      ) : null}
    </>
  );
}
