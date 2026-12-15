import { useState } from "react";
import { createFileRoute } from "@tanstack/react-router";
import { useQuery } from "@tanstack/react-query";
import { AppShell } from "@/components/AppShell";
import { Panel, RefreshButton, StatCard } from "@/components/collections/Bits";
import { SkeletonRows } from "@/components/collections/Skeleton";
import { Sheet, SheetContent, SheetHeader, SheetTitle } from "@/components/ui/sheet";
import { storedHandlerName } from "@/lib/handler-name";
import { longDate, STATUS_LABEL } from "@/lib/sales-format";

// Sales Orders: a read-only window on the RGF Sales Module (salesplatform.rareglobalfood.com) through the backend.
// Two tabs (drawn by the AppShell from the menu): On hold (credit control: why an order is held and the AR snapshot) and All orders. The Sales Platform
// keeps every order rule; this page only shows them. Hold, release and re-check come in phase 2.
type View = "held" | "all";
export const Route = createFileRoute("/sales-orders")({
  head: () => ({ meta: [{ title: "Sales Orders | Rare Global Food Finance Hub" }] }),
  validateSearch: (search: Record<string, unknown>): { view?: "all" } =>
    search["view"] === "all" ? { view: "all" } : {},
  component: SalesOrdersPage,
});

interface SalesOrder {
  id: string;
  so_number: string;
  zoho_so_number: string;
  status: string;
  customer_name: string;
  salesperson: string;
  channel: string;
  branch: string;
  warehouse: string;
  order_date: string;
  delivery_date: string;
  sub_total: number;
  tax_total: number;
  shipping: number;
  total: number;
  payment_terms: string;
  tax_inclusive: boolean;
  zoho_invoice_status: string;
  zoho_payment_status: string;
  zoho_shipment_status: string;
  hold: {
    reason: string;
    held_at: string;
    held_by: string;
    trigger: string;
    recheck_status: string;
    ar_snapshot: Record<string, unknown> | null;
  };
  reject_reason: string;
  approved_at: string;
  confirmed_at: string;
  updated_at: string;
  allowed_actions: string[];
  lines?: {
    item_name: string;
    sku: string;
    uom: string;
    quantity: number;
    rate: number;
    line_total: number;
    qty_invoiced: number;
  }[];
}
interface ListAnswer {
  configured?: boolean;
  items?: SalesOrder[];
  total?: number | null;
  page?: number;
  error?: string;
}

const STATUS_TONE: Record<string, string> = {
  held: "bg-destructive/12 text-destructive",
  for_approval: "bg-warning/15 text-warning",
  confirmed: "bg-secondary text-secondary-foreground",
  delivered: "bg-success/12 text-success",
};
const peso = (v: number) =>
  "PHP " +
  Number(v || 0).toLocaleString("en-PH", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
const label = (s: string) => (s ? s.replace(/_/g, " ") : "—");

async function load(params: Record<string, string>): Promise<ListAnswer> {
  const qs = new URLSearchParams(params);
  const who = storedHandlerName();
  if (who) qs.set("who", who);
  const r = await fetch(`/api/sales?${qs}`);
  const body = (await r.json().catch(() => ({}))) as ListAnswer;
  if (!r.ok) throw new Error(body.error || "The Sales Platform could not be read");
  return body;
}

function StatusPill({ status }: { status: string }) {
  return (
    <span
      className={`rounded-full px-2.5 py-0.5 text-[11px] font-semibold whitespace-nowrap ${STATUS_TONE[status] ?? "bg-muted text-muted-foreground"}`}
    >
      {STATUS_LABEL[status] ?? label(status)}
    </span>
  );
}

function SalesOrdersPage() {
  const { view: viewParam } = Route.useSearch();
  const view: View = viewParam === "all" ? "all" : "held";
  const [openId, setOpenId] = useState<string | null>(null);
  return (
    <AppShell
      title="Sales Orders"
      subtitle="From the RGF Sales Platform · read-only · order rules stay in the Sales Platform"
    >
      {view === "held" ? <HeldOrders onOpen={setOpenId} /> : <AllOrders onOpen={setOpenId} />}
      <OrderDrawer id={openId} onClose={() => setOpenId(null)} />
    </AppShell>
  );
}

function NotConnected() {
  return (
    <section className="surface-card p-6">
      <h2 className="text-base font-bold">The Sales Platform is not connected yet</h2>
      <p className="mt-2 max-w-2xl text-sm text-muted-foreground">
        This page reads sales orders from the RGF Sales Platform through the backend. It starts
        working once the Sales team provides the integration key and the backend has SALES_API_URL
        and SALES_API_KEY set. Nothing else in the Finance Hub depends on it.
      </p>
    </section>
  );
}

function Unavailable({ message }: { message: string }) {
  return (
    <p role="alert" className="px-4 py-6 text-sm text-destructive">
      Sales Platform unavailable: {message}. The rest of the Finance Hub keeps working.
    </p>
  );
}

function HeldOrders({ onOpen }: { onOpen: (id: string) => void }) {
  const { data, isLoading, isFetching, error, refetch } = useQuery({
    queryKey: ["sales", "held"],
    queryFn: () => load({ view: "held" }),
    refetchInterval: 300_000,
  });
  if (data && data.configured === false) return <NotConnected />;
  const items = data?.items ?? [];
  const total = items.reduce((t, o) => t + o.total, 0);
  const customers = new Set(items.map((o) => o.customer_name)).size;
  return (
    <>
      <div className="grid gap-4 sm:grid-cols-3">
        <StatCard label="Orders on hold" value={String(items.length)} tone="primary" />
        <StatCard label="Value on hold" value={peso(total)} />
        <StatCard label="Clients affected" value={String(customers)} />
      </div>
      <div className="mt-5">
        <Panel
          title="On hold"
          description="Orders the Sales Platform holds for credit, with the reason and the AR snapshot"
          action={<RefreshButton isFetching={isFetching} onRefresh={() => refetch()} />}
        >
          {isLoading ? <SkeletonRows /> : null}
          {error ? <Unavailable message={(error as Error).message} /> : null}
          <OrderTable items={items} onOpen={onOpen} held loading={isLoading} />
        </Panel>
      </div>
    </>
  );
}

function AllOrders({ onOpen }: { onOpen: (id: string) => void }) {
  const [status, setStatus] = useState("");
  const [q, setQ] = useState("");
  const [search, setSearch] = useState("");
  const [from, setFrom] = useState("");
  const [to, setTo] = useState("");
  const [page, setPage] = useState(1);
  const params: Record<string, string> = { view: "orders", page: String(page) };
  if (status) params["status"] = status;
  if (search) params["q"] = search;
  if (from) params["delivery_from"] = from;
  if (to) params["delivery_to"] = to;
  const { data, isLoading, isFetching, error, refetch } = useQuery({
    queryKey: ["sales", "orders", params],
    queryFn: () => load(params),
  });
  if (data && data.configured === false) return <NotConnected />;
  const items = data?.items ?? [];
  const reset = () => setPage(1);
  return (
    <>
      <form
        className="surface-card flex flex-wrap items-end gap-2.5 p-3"
        onSubmit={(e) => {
          e.preventDefault();
          setSearch(q.trim());
          reset();
        }}
      >
        <label className="flex min-w-[220px] flex-1 flex-col gap-1 text-xs font-semibold text-muted-foreground">
          Search
          <input
            value={q}
            onChange={(e) => setQ(e.target.value)}
            placeholder="Client or SO number…"
            maxLength={80}
            className="h-9 rounded-lg border border-border bg-background px-2.5 text-sm font-normal text-foreground"
          />
        </label>
        <label className="flex flex-col gap-1 text-xs font-semibold text-muted-foreground">
          Status
          <select
            value={status}
            onChange={(e) => {
              setStatus(e.target.value);
              reset();
            }}
            className="h-9 rounded-lg border border-border bg-background px-2 text-sm font-normal text-foreground"
          >
            <option value="">All statuses</option>
            {Object.entries(STATUS_LABEL).map(([k, v]) => (
              <option key={k} value={k}>
                {v}
              </option>
            ))}
          </select>
        </label>
        <label className="flex flex-col gap-1 text-xs font-semibold text-muted-foreground">
          Delivery from
          <input
            type="date"
            value={from}
            onChange={(e) => {
              setFrom(e.target.value);
              reset();
            }}
            className="h-9 rounded-lg border border-border bg-background px-2 text-sm font-normal text-foreground"
          />
        </label>
        <label className="flex flex-col gap-1 text-xs font-semibold text-muted-foreground">
          Delivery to
          <input
            type="date"
            value={to}
            onChange={(e) => {
              setTo(e.target.value);
              reset();
            }}
            className="h-9 rounded-lg border border-border bg-background px-2 text-sm font-normal text-foreground"
          />
        </label>
        <button
          type="submit"
          className="h-9 rounded-lg bg-primary px-4 text-sm font-semibold text-primary-foreground"
        >
          Search
        </button>
      </form>
      <div className="mt-5">
        <Panel
          title="Sales orders"
          description={`Page ${page}${typeof data?.total === "number" ? ` · ${data.total} orders in all` : ""}`}
          action={<RefreshButton isFetching={isFetching} onRefresh={() => refetch()} />}
        >
          {isLoading ? <SkeletonRows /> : null}
          {error ? <Unavailable message={(error as Error).message} /> : null}
          <OrderTable items={items} onOpen={onOpen} loading={isLoading} />
          <div className="flex items-center justify-end gap-2 border-t border-border px-4 py-3 text-sm">
            <button
              type="button"
              disabled={page <= 1}
              onClick={() => setPage((p) => Math.max(1, p - 1))}
              className="rounded-lg border border-border px-3 py-1.5 font-semibold disabled:opacity-40"
            >
              Previous
            </button>
            <button
              type="button"
              disabled={items.length === 0}
              onClick={() => setPage((p) => p + 1)}
              className="rounded-lg border border-border px-3 py-1.5 font-semibold disabled:opacity-40"
            >
              Next
            </button>
          </div>
        </Panel>
      </div>
    </>
  );
}

function OrderTable({
  items,
  onOpen,
  held = false,
  loading,
}: {
  items: SalesOrder[];
  onOpen: (id: string) => void;
  held?: boolean;
  loading: boolean;
}) {
  const cols = held ? 6 : 7;
  return (
    <div className="overflow-x-auto">
      <table className="w-full min-w-[860px] text-sm">
        <thead>
          <tr className="border-b border-border text-left text-[11px] uppercase tracking-wider text-muted-foreground">
            <th className="px-4 py-2.5 font-semibold">Client</th>
            <th className="px-4 py-2.5 font-semibold">SO number</th>
            {held ? (
              <th className="px-4 py-2.5 font-semibold">Hold reason</th>
            ) : (
              <>
                <th className="px-4 py-2.5 font-semibold">Status</th>
                <th className="px-4 py-2.5 font-semibold">Zoho invoice</th>
              </>
            )}
            <th className="px-4 py-2.5 font-semibold">Delivery</th>
            <th className="px-4 py-2.5 font-semibold">{held ? "Held since" : "Channel"}</th>
            <th className="px-4 py-2.5 text-right font-semibold">Total</th>
          </tr>
        </thead>
        <tbody className="divide-y divide-border">
          {items.map((o) => (
            <tr
              key={o.id}
              tabIndex={0}
              onClick={() => onOpen(o.id)}
              onKeyDown={(e) => (e.key === "Enter" ? onOpen(o.id) : undefined)}
              className="cursor-pointer hover:bg-muted/50"
            >
              <td className="px-4 py-3">
                <p className="font-semibold">{o.customer_name || "—"}</p>
                <p className="text-xs text-muted-foreground">
                  {[o.branch, o.salesperson].filter(Boolean).join(" · ")}
                </p>
              </td>
              <td className="px-4 py-3">
                <p className="font-mono text-xs whitespace-nowrap">{o.so_number || "—"}</p>
                {o.zoho_so_number ? (
                  <p className="text-xs text-muted-foreground">Zoho {o.zoho_so_number}</p>
                ) : null}
              </td>
              {held ? (
                <td className="px-4 py-3">
                  <p>{o.hold.reason || "—"}</p>
                  {o.hold.trigger ? (
                    <p className="text-xs text-muted-foreground">{label(o.hold.trigger)}</p>
                  ) : null}
                </td>
              ) : (
                <>
                  <td className="px-4 py-3">
                    <StatusPill status={o.status} />
                  </td>
                  <td className="px-4 py-3 text-xs capitalize">{label(o.zoho_invoice_status)}</td>
                </>
              )}
              <td className="px-4 py-3 whitespace-nowrap">{longDate(o.delivery_date)}</td>
              <td className="px-4 py-3 whitespace-nowrap">
                {held ? longDate(o.hold.held_at) : o.channel || "—"}
              </td>
              <td className="px-4 py-3 text-right tabular-nums whitespace-nowrap">
                {peso(o.total)}
              </td>
            </tr>
          ))}
          {!loading && items.length === 0 ? (
            <tr>
              <td colSpan={cols} className="px-4 py-8 text-center text-sm text-muted-foreground">
                {held ? "No orders are on hold." : "No orders match."}
              </td>
            </tr>
          ) : null}
        </tbody>
      </table>
    </div>
  );
}

function Field({ name, value }: { name: string; value: string }) {
  return (
    <div>
      <dt className="text-[11px] font-semibold uppercase tracking-wider text-muted-foreground">
        {name}
      </dt>
      <dd className="mt-0.5 text-sm">{value || "—"}</dd>
    </div>
  );
}

function OrderDrawer({ id, onClose }: { id: string | null; onClose: () => void }) {
  const { data, isLoading, error } = useQuery({
    queryKey: ["sales", "order", id],
    queryFn: async () => (await load({ view: "order", id: id ?? "" })) as { order?: SalesOrder },
    enabled: Boolean(id),
  });
  const o = data?.order;
  const ar = o?.hold.ar_snapshot;
  return (
    <Sheet open={Boolean(id)} onOpenChange={(open) => (open ? undefined : onClose())}>
      <SheetContent className="w-full overflow-y-auto sm:max-w-xl">
        <SheetHeader>
          <SheetTitle>{o ? `${o.so_number || "Sales order"}` : "Sales order"}</SheetTitle>
        </SheetHeader>
        {isLoading ? <SkeletonRows rows={4} /> : null}
        {error ? <Unavailable message={(error as Error).message} /> : null}
        {o ? (
          <div className="mt-4 space-y-5 px-1">
            <div className="flex flex-wrap items-center gap-2">
              <StatusPill status={o.status} />
              {o.zoho_so_number ? (
                <span className="text-xs text-muted-foreground">Zoho {o.zoho_so_number}</span>
              ) : null}
            </div>
            <dl className="grid grid-cols-2 gap-3">
              <Field name="Client" value={o.customer_name} />
              <Field name="Salesperson" value={o.salesperson} />
              <Field name="Branch" value={o.branch} />
              <Field name="Warehouse" value={o.warehouse} />
              <Field name="Order date" value={longDate(o.order_date)} />
              <Field name="Delivery date" value={longDate(o.delivery_date)} />
              <Field name="Payment terms" value={o.payment_terms} />
              <Field name="Channel" value={o.channel} />
              <Field name="Zoho invoice" value={label(o.zoho_invoice_status)} />
              <Field name="Zoho payment" value={label(o.zoho_payment_status)} />
              <Field name="Approved" value={longDate(o.approved_at)} />
              <Field name="Confirmed" value={longDate(o.confirmed_at)} />
            </dl>
            {o.status === "held" || o.hold.reason ? (
              <section className="rounded-lg border border-destructive/30 bg-destructive/5 p-3">
                <h3 className="text-sm font-bold">Credit hold</h3>
                <dl className="mt-2 grid grid-cols-2 gap-3">
                  <Field name="Reason" value={o.hold.reason} />
                  <Field name="Trigger" value={label(o.hold.trigger)} />
                  <Field name="Held since" value={longDate(o.hold.held_at)} />
                  <Field name="Held by" value={o.hold.held_by} />
                  <Field name="Balance re-check" value={label(o.hold.recheck_status)} />
                </dl>
                {ar ? (
                  <div className="mt-3">
                    <p className="text-[11px] font-semibold uppercase tracking-wider text-muted-foreground">
                      AR snapshot (from the Sales Platform)
                    </p>
                    <dl className="mt-1 grid grid-cols-2 gap-2">
                      {Object.entries(ar).map(([k, v]) => (
                        <Field
                          key={k}
                          name={label(k)}
                          value={typeof v === "number" ? peso(v) : String(v ?? "")}
                        />
                      ))}
                    </dl>
                  </div>
                ) : null}
              </section>
            ) : null}
            {o.lines?.length ? (
              <section>
                <h3 className="text-sm font-bold">Lines</h3>
                <table className="mt-2 w-full text-sm">
                  <thead>
                    <tr className="border-b border-border text-left text-[11px] uppercase tracking-wider text-muted-foreground">
                      <th className="py-1.5 font-semibold">Item</th>
                      <th className="py-1.5 text-right font-semibold">Qty</th>
                      <th className="py-1.5 text-right font-semibold">Rate</th>
                      <th className="py-1.5 text-right font-semibold">Invoiced</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-border">
                    {o.lines.map((l, i) => (
                      <tr key={`${l.sku}-${i}`}>
                        <td className="py-1.5">{l.item_name}</td>
                        <td className="py-1.5 text-right tabular-nums">
                          {l.quantity} {l.uom}
                        </td>
                        <td className="py-1.5 text-right tabular-nums">{peso(l.rate)}</td>
                        <td className="py-1.5 text-right tabular-nums">{l.qty_invoiced}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </section>
            ) : null}
            <dl className="grid grid-cols-2 gap-3 border-t border-border pt-3">
              <Field name="Sub total" value={peso(o.sub_total)} />
              <Field name={o.tax_inclusive ? "Tax (included)" : "Tax"} value={peso(o.tax_total)} />
              <Field name="Shipping" value={peso(o.shipping)} />
              <Field name="Total" value={peso(o.total)} />
            </dl>
            <p className="text-xs text-muted-foreground">
              Read-only. Hold, release and balance re-check will be added here once the Sales
              Platform has an accounting role
              {o.allowed_actions.length
                ? ` (the Sales Platform allows: ${o.allowed_actions.join(", ")})`
                : ""}
              .
            </p>
          </div>
        ) : null}
      </SheetContent>
    </Sheet>
  );
}
