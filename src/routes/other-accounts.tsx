import { Fragment, useMemo, useState } from "react";
import { createFileRoute } from "@tanstack/react-router";
import { AppShell } from "@/components/AppShell";
import { StatementActions } from "@/components/collections/StatementActions";
import { storedHandlerName } from "@/lib/handler-name";
import { accountClass, otherSection, type OtherSection } from "@/lib/account-class";
import { SkeletonRows } from "@/components/collections/Skeleton";
import { useQuery } from "@tanstack/react-query";
import { Panel, StatCard, RefreshButton } from "@/components/collections/Bits";
import { downloadCsv } from "@/lib/csv";
import { ownerName } from "@/lib/owner";
import { CreditLine } from "@/components/collections/CreditLine";
import {
  InvoiceTable,
  InvoiceToggle,
  type InvoiceRow,
} from "@/components/collections/InvoiceTable";

export const Route = createFileRoute("/other-accounts")({
  validateSearch: (search: Record<string, unknown>): { section?: OtherSection } =>
    search["section"] === "not-sales-team" ? { section: "not-sales-team" } : {},
  head: () => ({ meta: [{ title: "Other accounts | Rare Global Food Finance Hub" }] }),
  component: Page,
});

function Page() {
  const { section = "internal" } = Route.useSearch();
  const navigate = Route.useNavigate();
  return (
    <AppShell
      title="Reminders"
      subtitle="Other accounts: never texted or called, and never approved for reminders. The statement PDF can still be made."
    >
      <OtherAccountsContent
        section={section}
        onSection={(s) => navigate({ search: s === "internal" ? {} : { section: s } })}
      />
    </AppShell>
  );
}

interface Item {
  internal_account?: boolean;
  employee_account?: boolean;
  credit_terms?: string;
  credit_limit?: number | null;
  collection_schedule?: string;
  client_id: string;
  client_name: string;
  parent_name: string;
  sales_person: string;
  ar_owner: string;
  contact_person: string;
  phone: string;
  email: string;
  overdue: number;
  current: number;
  total: number;
  branch_count: number;
  invoices: InvoiceRow[];
  refreshed_at: string;
  sales_team: boolean | null;
}

/** Other accounts keep no record of who made a PDF: use the name already given this session, never ask. */
const previewName = () => storedHandlerName() || "Other accounts";

const peso = (v: number) =>
  "PHP " +
  Number(v || 0).toLocaleString("en-PH", { minimumFractionDigits: 2, maximumFractionDigits: 2 });

/** Clients with unpaid invoices whose CRM Account Owner is NOT in the 'Sales Team' group: read-only, never contacted. */
export function OtherAccountsContent({
  section,
  onSection,
}: {
  section: OtherSection;
  onSection: (s: OtherSection) => void;
}) {
  const { data, isLoading, isFetching, error, refetch } = useQuery({
    queryKey: ["contact-approvals"],
    queryFn: async () => {
      const r = await fetch("/api/contact-approvals");
      if (!r.ok) throw new Error("Fetch failed");
      return ((await r.json()).items ?? []) as Item[];
    },
    refetchInterval: 600000,
  });
  const all = useMemo(
    () =>
      (data ?? []).filter((i) =>
        accountClass({
          internal_account: i.internal_account === true,
          employee_account: i.employee_account === true,
          sales_team: i.sales_team,
        }),
      ),
    [data],
  );
  const sectionOf = (i: Item) =>
    otherSection(
      accountClass({
        internal_account: i.internal_account === true,
        employee_account: i.employee_account === true,
        sales_team: i.sales_team,
      })!,
    );
  const items = all.filter((i) => sectionOf(i) === section);
  const counts = {
    internal: all.filter((i) => sectionOf(i) === "internal").length,
    "not-sales-team": all.filter((i) => sectionOf(i) === "not-sales-team").length,
  };
  const [q, setQ] = useState("");
  const [open, setOpen] = useState<string | null>(null);
  // Invoices left out of each client's PDF, ticked in the invoice table as on the Overdue tab (Prince, 16 Dec).
  const [unticked, setUnticked] = useState<Record<string, Set<string>>>({});
  const untickedOf = (i: Item) => unticked[i.client_id] ?? new Set<string>();
  const toggleInvoice = (i: Item, n: string) =>
    setUnticked((prev) => {
      const next = new Set(prev[i.client_id] ?? []);
      if (next.has(n)) next.delete(n);
      else next.add(n);
      return { ...prev, [i.client_id]: next };
    });
  const visible = items.filter(
    (i) =>
      !q ||
      `${i.client_name} ${i.ar_owner} ${i.contact_person} ${i.sales_person}`
        .toLowerCase()
        .includes(q.toLowerCase()),
  );
  const control =
    "h-9 rounded-lg border border-border bg-background px-2.5 text-sm focus:outline-none focus:ring-2 focus:ring-primary/40";
  return (
    <>
      <div className="mb-4 flex justify-end">
        <RefreshButton isFetching={isFetching} onRefresh={() => refetch()} />
      </div>
      <div className="mb-4 flex flex-wrap gap-2" role="tablist">
        {(
          [
            ["internal", "Internal Account-Employee"],
            ["not-sales-team", "Not contacted: owner not in Sales Team"],
          ] as const
        ).map(([id, label]) => (
          <button
            key={id}
            type="button"
            role="tab"
            aria-selected={section === id}
            onClick={() => onSection(id)}
            className={`rounded-full border px-3.5 py-1.5 text-sm font-semibold ${
              section === id
                ? "border-primary bg-primary text-primary-foreground"
                : "border-border hover:bg-muted"
            }`}
          >
            {label} <span className="tabular-nums opacity-80">({counts[id]})</span>
          </button>
        ))}
      </div>
      <div className="grid gap-4 sm:grid-cols-2">
        <StatCard
          label={
            section === "internal" ? "Internal / employee accounts" : "Owner not in Sales Team"
          }
          value={String(items.length)}
          hint="Never texted or called. Statement PDF can be built."
        />
        <StatCard
          label="Outstanding"
          value={peso(items.reduce((t, i) => t + i.total, 0))}
          hint={peso(items.reduce((t, i) => t + i.overdue, 0)) + " overdue"}
        />
      </div>
      <div className="surface-card mt-5 flex flex-wrap items-center gap-2.5 p-3">
        <input
          value={q}
          onChange={(e) => setQ(e.target.value)}
          placeholder="Search client, owner, contact…"
          className={`${control} min-w-[220px] flex-1`}
        />
        <button
          type="button"
          onClick={() =>
            downloadCsv(
              "other-accounts",
              [
                "Client",
                "Parent",
                "Account owner",
                "Internal",
                "Contact",
                "Phone",
                "Email",
                "Branches",
                "Overdue",
                "Current",
                "Total",
              ],
              visible.map((i) => [
                i.client_name,
                i.parent_name,
                ownerName(i.ar_owner),
                i.internal_account ? "Yes" : "",
                i.contact_person,
                i.phone,
                i.email,
                i.branch_count,
                i.overdue,
                i.current,
                i.total,
              ]),
            )
          }
          className="h-9 rounded-lg border border-border px-3 text-sm font-semibold hover:bg-muted"
        >
          Export CSV
        </button>
      </div>
      <div className="mt-5">
        <Panel
          title={
            section === "internal"
              ? "Internal Account-Employee: never contacted"
              : "Not contacted: owner not in Sales Team"
          }
          description={`${visible.length} shown`}
        >
          {isLoading ? <SkeletonRows /> : null}
          {error ? (
            <p className="px-4 py-6 text-sm text-destructive">Could not load accounts.</p>
          ) : null}
          <div className="overflow-x-auto">
            <table className="w-full min-w-[900px] text-sm">
              <thead>
                <tr className="border-b border-border text-left text-[11px] uppercase tracking-wider text-muted-foreground">
                  <th className="px-3 py-2.5 font-semibold">Client</th>
                  <th className="px-3 py-2.5 font-semibold">Account owner</th>
                  <th className="px-3 py-2.5 font-semibold">Contact</th>
                  <th className="px-3 py-2.5 text-right font-semibold">Branches</th>
                  <th className="px-3 py-2.5 text-right font-semibold">Overdue</th>
                  <th className="px-3 py-2.5 text-right font-semibold">Total</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-border">
                {visible.map((i) => (
                  <Fragment key={i.client_id}>
                    <tr>
                      <td className="px-3 py-3">
                        <a
                          href={`/clients/${encodeURIComponent(i.client_id)}`}
                          className="font-semibold hover:underline"
                          onClick={(e) => e.stopPropagation()}
                        >
                          {i.client_name}
                        </a>
                        {i.internal_account ? (
                          <span
                            title="Internal Rare account: never contacted"
                            className="ml-2 rounded-full bg-secondary px-2 py-0.5 align-middle text-[10px] font-bold uppercase tracking-wide text-secondary-foreground"
                          >
                            Internal
                          </span>
                        ) : null}
                        {i.employee_account && !i.internal_account ? (
                          <span
                            title="Account owner is a Rare employee: never contacted"
                            className="ml-2 rounded-full bg-secondary px-2 py-0.5 align-middle text-[10px] font-bold uppercase tracking-wide text-secondary-foreground"
                          >
                            Employee
                          </span>
                        ) : null}
                        {(() => {
                          const left = untickedOf(i);
                          const chosen = i.invoices.filter((v) => !left.has(v.number));
                          const sum = chosen.reduce((t, v) => t + Number(v.balance || 0), 0);
                          return (
                            <>
                              <p className="mt-1 text-[11px] font-semibold text-primary">
                                {`${chosen.length} of ${i.invoices.length} invoices selected · ${peso(sum)} in the PDF`}
                              </p>
                              <p className="mt-1">
                                {chosen.length ? (
                                  <StatementActions
                                    clientId={i.client_id}
                                    clientName={i.client_name}
                                    excluded={[...left]}
                                    approved={false}
                                    pdfWithoutApproval
                                    getName={previewName}
                                  />
                                ) : (
                                  <span className="text-[11px] text-muted-foreground">
                                    Tick at least one invoice to build the PDF
                                  </span>
                                )}
                              </p>
                            </>
                          );
                        })()}
                        {i.credit_terms || i.credit_limit ? (
                          <CreditLine terms={i.credit_terms} limit={i.credit_limit} />
                        ) : null}

                        <div className="mt-1">
                          <InvoiceToggle
                            count={i.invoices.length}
                            open={open === i.client_id}
                            onToggle={() => setOpen(open === i.client_id ? null : i.client_id)}
                          />
                        </div>
                        <p className="mt-1 text-[10px] text-muted-foreground">
                          Data from Zoho:{" "}
                          {i.refreshed_at
                            ? new Date(i.refreshed_at).toLocaleString("en-PH", {
                                month: "short",
                                day: "numeric",
                                hour: "numeric",
                                minute: "2-digit",
                              })
                            : "–"}
                        </p>
                      </td>
                      <td className="px-3 py-3">{ownerName(i.ar_owner) || "–"}</td>
                      <td className="px-3 py-3 text-xs">
                        <p className="font-semibold">{i.contact_person || "No contact person"}</p>
                        <p>{i.phone || "No phone"}</p>
                        <p className="truncate">{i.email || "No email"}</p>
                      </td>
                      <td className="px-3 py-3 text-right tabular-nums">{i.branch_count}</td>
                      <td className="px-3 py-3 text-right font-semibold tabular-nums text-destructive">
                        {i.overdue ? peso(i.overdue) : "–"}
                      </td>
                      <td className="px-3 py-3 text-right font-semibold tabular-nums">
                        {peso(i.total)}
                      </td>
                    </tr>
                    {open === i.client_id ? (
                      <tr>
                        <td colSpan={6} className="px-3 pb-4">
                          <InvoiceTable
                            invoices={i.invoices}
                            selectable={{
                              unticked: untickedOf(i),
                              onToggle: (n) => toggleInvoice(i, n),
                            }}
                          />
                        </td>
                      </tr>
                    ) : null}
                  </Fragment>
                ))}
                {!isLoading && visible.length === 0 ? (
                  <tr>
                    <td colSpan={6} className="px-4 py-8 text-center text-sm text-muted-foreground">
                      None. (Accounts appear here after their next Zoho refresh.)
                    </td>
                  </tr>
                ) : null}
              </tbody>
            </table>
          </div>
        </Panel>
      </div>
    </>
  );
}
