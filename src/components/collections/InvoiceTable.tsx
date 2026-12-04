// Open invoices of one client (Contact Approvals, 5+ branch accounts, Other Accounts): the same table everywhere.
export interface InvoiceRow {
  branch: string;
  number: string;
  date: string;
  due: string;
  amount: number;
  balance: number;
  status: string;
  po: string;
  /** Zoho Inventory "Date Counter" (payment terms often run from it); empty = not yet countered / not refreshed. */
  counter?: string;
  /** Unticked at approval: not sent to the client this cycle (Contact Approvals invoice selection). */
  excluded?: boolean;
}

const peso = (v: number) =>
  "PHP " +
  Number(v || 0).toLocaleString("en-PH", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
const day = (v: string) =>
  v
    ? new Date(v).toLocaleDateString("en-PH", { month: "short", day: "numeric", year: "numeric" })
    : "";

/** 'Show N invoice(s)' / 'Hide invoices' toggle. */
export function InvoiceToggle({
  count,
  open,
  onToggle,
}: {
  count: number;
  open: boolean;
  onToggle: () => void;
}) {
  return (
    <button
      type="button"
      onClick={onToggle}
      className="rounded-full border border-border px-2 py-0.5 text-[10px] font-semibold hover:bg-muted"
    >
      {open ? "Hide invoices" : `Show ${count} invoice(s)`}
    </button>
  );
}

export function InvoiceTable({
  invoices,
  selectable,
  channels,
}: {
  invoices: InvoiceRow[];
  /** Contact Approvals: tick boxes; only ticked invoices are sent (statement, texts, email, calls). */
  selectable?: { unticked: Set<string>; onToggle: (invoiceNumber: string) => void } | undefined;
  /** What Accounting lets the agents do per invoice. `pdfOnly` (5+ branches): text and call cannot be ticked. */
  channels?:
    | {
        choiceOf: (invoiceNumber: string) => { pdf: boolean; text: boolean; call: boolean };
        onToggle: (invoiceNumber: string, channel: "pdf" | "text" | "call") => void;
        pdfOnly: boolean;
      }
    | undefined;
}) {
  if (!invoices.length)
    return <p className="py-1 text-xs text-muted-foreground">No open invoices.</p>;
  return (
    <div className="overflow-x-auto">
      <table className="w-full text-xs">
        <thead>
          <tr className="text-left text-muted-foreground">
            {selectable ? (
              <th className="py-1 pr-2" title="Ticked invoices are sent to the client">
                Send
              </th>
            ) : null}
            {selectable && channels
              ? (["PDF", "Text", "Call"] as const).map((h) => (
                  <th
                    key={h}
                    className="py-1 pr-2"
                    title={`Let the agent send this invoice by ${h.toLowerCase()}`}
                  >
                    {h}
                  </th>
                ))
              : null}
            <th className="py-1 pr-3">Invoice</th>
            <th className="py-1 pr-3">Branch</th>
            <th className="py-1 pr-3">Date</th>
            <th className="py-1 pr-3">Due date</th>
            <th className="py-1 pr-3">Counter date</th>
            <th className="py-1 pr-3 text-right">Amount</th>
            <th className="py-1 pr-3 text-right">Balance</th>
            <th className="py-1 pr-3">Status</th>
            <th className="py-1">PO</th>
          </tr>
        </thead>
        <tbody>
          {invoices.map((v, k) => (
            <tr
              key={k}
              className={`border-t border-border ${selectable?.unticked.has(v.number) ? "opacity-50" : ""}`}
            >
              {selectable ? (
                <td className="py-1 pr-2">
                  <input
                    type="checkbox"
                    aria-label={`Send invoice ${v.number}`}
                    checked={!selectable.unticked.has(v.number)}
                    onChange={() => {
                      selectable.onToggle(v.number);
                    }}
                    className="h-4 w-4 accent-primary"
                  />
                </td>
              ) : null}
              {selectable && channels
                ? (["pdf", "text", "call"] as const).map((ch) => {
                    const off = selectable.unticked.has(v.number);
                    const locked = channels.pdfOnly && ch !== "pdf";
                    return (
                      <td key={ch} className="py-1 pr-2">
                        <input
                          type="checkbox"
                          aria-label={`${ch} for invoice ${v.number}`}
                          checked={!off && !locked && channels.choiceOf(v.number)[ch]}
                          disabled={off || locked}
                          title={locked ? "5+ branches: PDF only" : undefined}
                          onChange={() => {
                            channels.onToggle(v.number, ch);
                          }}
                          className="h-4 w-4 accent-primary"
                        />
                      </td>
                    );
                  })
                : null}
              <td className="py-1 pr-3 font-semibold">
                {v.number}
                {selectable?.unticked.has(v.number) ? (
                  <span className="ml-1 rounded bg-muted px-1 text-[10px] font-normal text-muted-foreground">
                    not sent
                  </span>
                ) : null}
              </td>
              <td className="py-1 pr-3">{v.branch}</td>
              <td className="py-1 pr-3">{day(v.date)}</td>
              <td className="py-1 pr-3">{day(v.due)}</td>
              <td className="py-1 pr-3">{v.counter ? day(v.counter) : "–"}</td>
              <td className="py-1 pr-3 text-right tabular-nums">{peso(v.amount)}</td>
              <td className="py-1 pr-3 text-right tabular-nums">{peso(v.balance)}</td>
              <td
                className={`py-1 pr-3 font-semibold ${v.status === "OVERDUE" ? "text-destructive" : ""}`}
              >
                {v.status || "–"}
              </td>
              <td className="py-1">{v.po || "–"}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
