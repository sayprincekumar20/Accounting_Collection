import { useQuery } from "@tanstack/react-query";
import { Panel } from "@/components/collections/Bits";
import { daysOverdue, shortDate } from "@/lib/collections";
import { dayDate, money } from "@/lib/client-list";

// The client's open invoices, oldest due first (from the client snapshot).
export function ClientInvoices({
  clientId,
  compact = false,
}: {
  clientId: string;
  compact?: boolean;
}) {
  const { data } = useQuery({
    queryKey: ["client-snapshot", clientId],
    queryFn: async () => {
      const r = await fetch(`/api/client-snapshot?client_id=${encodeURIComponent(clientId)}`);
      if (!r.ok) throw new Error("snapshot");
      return (await r.json()) as {
        invoices?: {
          branch: string;
          number: string;
          due: string;
          balance: number;
          status: string;
        }[];
      };
    },
  });
  const invoices = data?.invoices ?? [];
  if (compact)
    return (
      <Panel title={`Open invoices · ${invoices.length}`}>
        {invoices.length === 0 ? (
          <p className="px-4 py-3 text-sm text-muted-foreground">No open invoices.</p>
        ) : (
          <ul className="max-h-72 divide-y divide-border overflow-y-auto text-sm">
            {invoices.map((i) => (
              <li key={i.number} className="flex items-baseline justify-between gap-3 px-4 py-2">
                <span className="min-w-0">
                  <span className="font-semibold">#{i.number}</span>
                  <span className="text-muted-foreground"> · due {dayDate(i.due)}</span>
                  {i.branch ? (
                    <span className="block truncate text-xs text-muted-foreground">{i.branch}</span>
                  ) : null}
                </span>
                <span className="shrink-0 font-semibold tabular-nums">{money(i.balance)}</span>
              </li>
            ))}
          </ul>
        )}
      </Panel>
    );
  return (
    <Panel title="Open invoices" description="What the reminders are about">
      {invoices.length === 0 ? (
        <p className="px-4 py-3 text-sm text-muted-foreground">No open invoices.</p>
      ) : (
        <table className="w-full text-sm">
          <thead className="text-left text-[11px] uppercase tracking-wider text-muted-foreground">
            <tr>
              <th className="px-4 py-2">Invoice</th>
              <th className="px-4 py-2">Branch</th>
              <th className="px-4 py-2">Due</th>
              <th className="px-4 py-2">Status</th>
              <th className="px-4 py-2 text-right">Balance</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-border">
            {invoices.map((i) => (
              <tr key={i.number}>
                <td className="px-4 py-2 font-medium">{i.number}</td>
                <td className="px-4 py-2">{i.branch}</td>
                <td className="px-4 py-2">
                  {shortDate(i.due)}
                  {daysOverdue(i.due) > 0 ? ` · ${daysOverdue(i.due)} d` : ""}
                </td>
                <td className="px-4 py-2 capitalize">{i.status.toLowerCase()}</td>
                <td className="whitespace-nowrap px-4 py-2 text-right tabular-nums">
                  {money(i.balance)}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </Panel>
  );
}
