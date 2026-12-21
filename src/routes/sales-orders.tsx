import { useEffect, useState, type ReactNode } from "react";
import { createFileRoute } from "@tanstack/react-router";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { AppShell } from "@/components/AppShell";
import { RefreshButton } from "@/components/collections/Bits";
import { SkeletonRows } from "@/components/collections/Skeleton";
import {
  Dialog,
  DialogContent,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { getHandlerName } from "@/lib/handler-name";
import {
  ACTION_LABEL,
  canDecide,
  decisionWords,
  pesos,
  salesDate,
  STATUS_LABEL,
} from "@/lib/sales-format";

// Sales orders on AR hold. The RGF Sales Platform sends each held order here by webhook; the AR team opens it, laid
// out like the Sales Platform's own order page, and decides: Release (with a reason), Keep on hold (with a note) or
// Re-check balance. The decision goes back to the Sales Platform, which applies it and confirms. Edit, confirm and
// void stay in the Sales Platform.
export const Route = createFileRoute("/sales-orders")({
  head: () => ({ meta: [{ title: "Sales orders | Rare Global Food Finance Hub" }] }),
  component: SalesOrdersPage,
});

interface Line {
  line_id: string;
  item_name: string;
  sku: string;
  category: string;
  uom: string;
  quantity: number;
  order_in_box: boolean;
  boxes: number | null;
  kg_per_box: number | null;
  rate: number;
  line_total: number;
  tax_name: string;
  tax_percentage: number | null;
  tax_amount: number;
  est_cost: number;
  margin_pct: number;
  qty_packed: number;
  qty_shipped: number;
  qty_invoiced: number;
}
interface Decision {
  decision_id: string;
  action: string;
  reason: string;
  decided_by: string;
  decided_at: string;
  state: string;
  attempts: number;
  last_error: string;
  result_message: string;
}
interface SalesOrder {
  id: string;
  so_number: string;
  zoho_so_number: string;
  status: string;
  held: boolean;
  customer_name: string;
  salesperson: string;
  channel: string;
  branch: string;
  warehouse: string;
  created_by: string;
  created_at: string;
  order_date: string;
  delivery_date: string;
  customer_po: string;
  fulfillment_type: string;
  payment_requirements: string;
  transport_mode: string;
  notes: string;
  shipping_address: string;
  billing_address: string;
  sub_total: number;
  tax_total: number;
  shipping: number;
  total: number;
  payment_terms: string;
  zoho_invoice_status: string;
  hold: {
    reason: string;
    held_at: string;
    held_by: string;
    trigger: string;
    threshold: number | null;
    overdue_at_hold: number | null;
  };
  customer_ar: { overdue_balance: number | null; total_receivable: number | null; as_of: string };
  release: { reason: string; released_by: string; released_at: string; source: string };
  recheck: { status: string; checked_at: string };
  received_at: string;
  not_in_snapshot_at: string;
  pending_decision: Decision | null;
  decisions: Decision[];
  lines?: Line[];
}
interface Status {
  configured?: boolean;
  decisions_ready?: boolean;
  last_webhook_at?: string;
}
interface ListAnswer {
  configured?: boolean;
  items?: SalesOrder[];
  total?: number;
}

async function load<T>(params: Record<string, string>): Promise<T> {
  const r = await fetch(`/api/sales?${new URLSearchParams(params)}`);
  const body = (await r.json().catch(() => ({}))) as T & { error?: string };
  if (!r.ok) throw new Error(body.error || "Sales orders could not be read");
  return body;
}

const FILTERS = [
  ["held", "On hold (AR)"],
  ["", "All"],
  ["confirmed", "Confirmed"],
  ["for_approval", "For approval"],
  ["not_on_hold", "No longer on hold"],
  ["void", "Void"],
] as const;

const statusWord = (s: string) => (STATUS_LABEL[s] ?? s.replace(/_/g, " ")).toUpperCase();
const plain = (s: string) => (s ? s.replace(/_/g, " ") : "");
const toneClass = {
  wait: "bg-warning/15 text-foreground",
  ok: "bg-success/10 text-success",
  bad: "bg-destructive/10 text-destructive",
} as const;

function SalesOrdersPage() {
  const [status, setStatus] = useState("held");
  const [q, setQ] = useState("");
  const [search, setSearch] = useState("");
  const [openId, setOpenId] = useState<string | null>(null);
  const setup = useQuery({
    queryKey: ["sales", "status"],
    queryFn: () => load<Status>({ view: "status" }),
  });
  const params: Record<string, string> = { view: "orders" };
  if (status) params["status"] = status;
  if (search) params["q"] = search;
  const list = useQuery({
    queryKey: ["sales", "orders", params],
    queryFn: () => load<ListAnswer>(params),
    refetchInterval: 60_000,
  });
  const items = list.data?.items ?? [];
  const first = items[0]?.id ?? null;
  useEffect(() => {
    if (!openId && first) setOpenId(first);
  }, [first, openId]);

  if (setup.data?.configured === false || list.data?.configured === false)
    return (
      <AppShell title="Sales orders" subtitle="Sales orders: from the RGF Sales Platform">
        <section className="surface-card p-6">
          <h2 className="text-base font-bold">The Sales Platform is not connected yet</h2>
          <p className="mt-2 max-w-2xl text-sm text-muted-foreground">
            Held orders appear here once the Sales Platform sends them. The backend needs
            SALES_WEBHOOK_SECRET set, and the Sales Platform needs the same secret. Nothing else in
            the Finance Hub depends on it.
          </p>
        </section>
      </AppShell>
    );

  return (
    <AppShell
      title="Sales orders"
      subtitle="Sales orders: AR decides on orders the Sales Platform put on hold"
      actions={<RefreshButton isFetching={list.isFetching} onRefresh={() => list.refetch()} />}
    >
      {setup.data && !setup.data.decisions_ready ? (
        <p className="surface-card mb-4 px-4 py-3 text-sm text-muted-foreground">
          Decisions cannot be sent yet: the Sales Platform&apos;s address (SALES_DECISION_URL) is
          not set. Held orders can still be reviewed.
        </p>
      ) : null}
      <div className="grid gap-4 lg:grid-cols-[320px_minmax(0,1fr)]">
        <aside className="surface-card self-start overflow-hidden">
          <form
            className="flex flex-wrap gap-2 border-b border-border p-3"
            onSubmit={(e) => {
              e.preventDefault();
              setSearch(q.trim());
              setOpenId(null);
            }}
          >
            <label className="flex items-center gap-1.5 rounded-md border border-border px-2 py-1 text-xs text-muted-foreground">
              Status:
              <select
                aria-label="Status"
                value={status}
                onChange={(e) => {
                  setStatus(e.target.value);
                  setOpenId(null);
                }}
                className="bg-transparent font-semibold text-foreground"
              >
                {FILTERS.map(([v, l]) => (
                  <option key={v} value={v}>
                    {l}
                  </option>
                ))}
              </select>
            </label>
            <input
              value={q}
              onChange={(e) => setQ(e.target.value)}
              placeholder="Search client or SO #"
              maxLength={80}
              aria-label="Search"
              className="h-8 min-w-0 flex-1 rounded-md border border-border bg-background px-2 text-xs"
            />
          </form>
          <p className="border-b border-border px-3 py-2 text-xs text-muted-foreground">
            {list.isLoading ? "Loading…" : `${list.data?.total ?? items.length} orders`}
          </p>
          {list.isLoading ? <SkeletonRows rows={4} /> : null}
          {list.error ? (
            <p role="alert" className="p-3 text-sm text-destructive">
              {list.error.message}
            </p>
          ) : null}
          <ul className="max-h-[70vh] divide-y divide-border overflow-y-auto">
            {items.map((o) => (
              <li key={o.id}>
                <button
                  type="button"
                  onClick={() => setOpenId(o.id)}
                  aria-current={openId === o.id}
                  className={`block w-full px-3 py-3 text-left text-xs hover:bg-muted/50 ${openId === o.id ? "border-l-2 border-primary bg-primary/5" : ""}`}
                >
                  <span className="flex justify-between gap-2 font-bold">
                    <span>{o.so_number || o.id}</span>
                    <span className={o.status === "void" ? "line-through" : ""}>
                      {pesos(o.total)}
                    </span>
                  </span>
                  <span className="mt-0.5 flex justify-between gap-2">
                    <span
                      className={`text-[10px] font-bold tracking-wider ${o.held ? "text-primary" : "text-muted-foreground"}`}
                    >
                      {statusWord(o.status)}
                    </span>
                    <span className="text-muted-foreground">
                      Delivery {o.delivery_date ? salesDate(o.delivery_date) : "—"}
                    </span>
                  </span>
                  <span className="mt-1 block">{o.customer_name}</span>
                  {o.pending_decision ? (
                    <span className="mt-2 inline-block rounded-full bg-warning/15 px-2 py-0.5 text-[10px] font-semibold">
                      {ACTION_LABEL[o.pending_decision.action]} sent · waiting
                    </span>
                  ) : null}
                </button>
              </li>
            ))}
            {!list.isLoading && !list.error && items.length === 0 ? (
              <li className="p-4 text-center text-sm text-muted-foreground">
                {status === "held" ? "No orders are on AR hold." : "No orders match."}
                {setup.data && !setup.data.last_webhook_at ? (
                  <span className="mt-1 block text-xs">
                    Nothing has been received from the Sales Platform yet.
                  </span>
                ) : null}
              </li>
            ) : null}
          </ul>
        </aside>
        {openId ? (
          <OrderPane key={openId} id={openId} canSend={Boolean(setup.data?.decisions_ready)} />
        ) : (
          <section className="surface-card p-8 text-center text-sm text-muted-foreground">
            Pick an order on the left.
          </section>
        )}
      </div>
    </AppShell>
  );
}

function Card({ title, children }: { title?: string; children: ReactNode }) {
  return (
    <section className="surface-card p-4">
      {title ? (
        <h3 className="mb-2 text-[11px] font-bold uppercase tracking-wider">{title}</h3>
      ) : null}
      {children}
    </section>
  );
}

function Pair({ name, value }: { name: string; value: ReactNode }) {
  return (
    <div>
      <p className="text-[10px] font-semibold uppercase tracking-wider text-muted-foreground">
        {name}
      </p>
      <p className="mt-0.5 text-sm">{value || "—"}</p>
    </div>
  );
}

function Row({ name, value }: { name: string; value: ReactNode }) {
  return (
    <div className="grid grid-cols-[110px_1fr] gap-2 border-b border-border py-1.5 text-xs last:border-0">
      <span className="font-semibold text-muted-foreground">{name}</span>
      <span>{value || "—"}</span>
    </div>
  );
}

type Action = "release" | "keep_on_hold" | "recheck_balance";

function OrderPane({ id, canSend }: { id: string; canSend: boolean }) {
  const qc = useQueryClient();
  const detail = useQuery({
    queryKey: ["sales", "order", id],
    queryFn: () => load<{ order?: SalesOrder }>({ view: "order", id }),
    // while a decision is on its way, look again every 15 seconds for the Sales Platform's answer
    refetchInterval: (query) => (query.state.data?.order?.pending_decision ? 15_000 : false),
  });
  const [pending, setPending] = useState<Action | null>(null);
  const [reason, setReason] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  const o = detail.data?.order;
  if (detail.isLoading) return <SkeletonRows rows={6} />;
  if (detail.error || !o)
    return (
      <p role="alert" className="surface-card p-4 text-sm text-destructive">
        {detail.error?.message ?? "Order not found"}
      </p>
    );

  const needsReason = pending === "release" || pending === "keep_on_hold";
  const run = async () => {
    if (!pending) return;
    const who = getHandlerName();
    if (!who) return;
    setBusy(true);
    setError("");
    try {
      const r = await fetch("/api/sales", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ id: o.id, action: pending, reason: reason.trim(), who }),
      });
      const body = (await r.json().catch(() => ({}))) as { error?: string };
      if (!r.ok) throw new Error(body.error || "The decision could not be sent");
      setPending(null);
      setReason("");
      await qc.invalidateQueries({ queryKey: ["sales"] });
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setBusy(false);
    }
  };

  const lines = o.lines ?? [];
  const waiting = o.pending_decision;
  const latest = o.decisions[0];
  const shown = waiting ?? latest;
  const words = shown ? decisionWords(shown) : null;
  return (
    <div className="min-w-0 space-y-4">
      <section className="surface-card p-4">
        <div className="flex flex-wrap items-start justify-between gap-2">
          <h2 className="text-lg font-bold">
            {o.so_number}{" "}
            <span className="text-xs font-normal uppercase text-muted-foreground">
              {o.customer_name}
            </span>
          </h2>
          <span
            className={`text-[10px] font-bold tracking-wider ${o.held ? "text-primary" : "text-muted-foreground"}`}
          >
            {statusWord(o.status)}
          </span>
        </div>
        {canDecide(o) ? (
          <div className="mt-3 flex flex-wrap gap-2">
            {(["release", "keep_on_hold", "recheck_balance"] as const).map((a) => (
              <button
                key={a}
                type="button"
                disabled={!canSend}
                title={canSend ? undefined : "The Sales Platform's address is not set yet"}
                onClick={() => {
                  setError("");
                  setPending(a);
                }}
                className="rounded-md border border-border px-3 py-1.5 text-xs font-semibold hover:bg-muted disabled:opacity-50"
              >
                {a === "release" ? "✓ " : a === "recheck_balance" ? "⟳ " : ""}
                {ACTION_LABEL[a]}
              </button>
            ))}
          </div>
        ) : null}
        <div className="mt-3 flex flex-wrap gap-8">
          <Pair name="Created" value={salesDate(o.created_at || o.order_date, true)} />
          {o.hold.held_at ? <Pair name="Held" value={salesDate(o.hold.held_at, true)} /> : null}
          {o.received_at ? (
            <Pair name="Last update received" value={salesDate(o.received_at, true)} />
          ) : null}
        </div>
        {shown && words && (waiting || latest?.state !== "applied" || !o.held) ? (
          <p role="status" className={`mt-3 rounded-md px-3 py-2 text-sm ${toneClass[words.tone]}`}>
            <span className="font-semibold">
              {ACTION_LABEL[shown.action]} by {shown.decided_by}
            </span>
            {shown.reason ? ` (“${shown.reason}”)` : ""}: {words.text}
          </p>
        ) : null}
        {o.not_in_snapshot_at ? (
          <p className="mt-3 text-xs text-muted-foreground">
            Not in the Sales Platform&apos;s nightly list of held orders (
            {salesDate(o.not_in_snapshot_at, true)}): it was released or changed there.
          </p>
        ) : null}
      </section>

      {o.held || o.hold.reason ? (
        <Card title="Why it is on hold">
          <div className="rounded-md border-l-4 border-primary bg-warning/15 p-3 text-xs">
            <p className="font-bold uppercase text-primary">
              {o.hold.reason ||
                `Held automatically — overdue balance of ${pesos(o.hold.overdue_at_hold ?? o.customer_ar.overdue_balance)}`}
            </p>
            {o.hold.held_by || o.hold.held_at ? (
              <p className="mt-1 text-primary">
                Triggered
                {o.hold.held_by
                  ? ` when ${o.hold.held_by} ${o.hold.trigger === "manual" ? "held it" : "pressed Confirm"}`
                  : ""}
                {o.hold.held_at ? ` · ${salesDate(o.hold.held_at, true)}` : ""}
              </p>
            ) : null}
            {o.hold.overdue_at_hold !== null ? (
              <p className="text-primary">
                Overdue balance at the time: {pesos(o.hold.overdue_at_hold)}
              </p>
            ) : null}
            {o.hold.threshold !== null ? (
              <p className="text-primary">At or above the {pesos(o.hold.threshold)} limit.</p>
            ) : null}
            <p className="mt-2 border-t border-dashed border-primary/30 pt-2 text-primary">
              Released when the customer settles — Re-check balance confirms it — or when the AR
              team releases it, giving a reason. A release goes to Confirmed, or to For Approval if
              the order still needs approval.
            </p>
          </div>
        </Card>
      ) : null}

      <div className="grid gap-4 xl:grid-cols-[minmax(0,1fr)_340px]">
        <div className="min-w-0 space-y-4">
          <Card>
            <p className="mb-2 text-xs font-bold">
              Lines <span className="ml-1 rounded-full bg-muted px-1.5">{lines.length}</span>
            </p>
            {lines.map((l, i) => (
              <div
                key={`${l.line_id || l.sku}-${i}`}
                className="flex justify-between gap-4 border-t border-border py-2 text-xs"
              >
                <div className="min-w-0">
                  <p className="font-bold uppercase">{l.item_name}</p>
                  <p className="mt-1 flex flex-wrap gap-1">
                    {l.sku ? (
                      <span className="rounded-full bg-muted px-2 text-[10px]">SKU {l.sku}</span>
                    ) : null}
                    {l.category ? (
                      <span className="rounded-full bg-muted px-2 text-[10px]">{l.category}</span>
                    ) : null}
                  </p>
                  <p className="mt-1 text-muted-foreground">
                    {l.tax_name
                      ? `${l.tax_name}${l.tax_percentage !== null ? ` ${l.tax_percentage}%` : ""}`
                      : "No tax"}
                    {l.tax_amount ? ` (${pesos(l.tax_amount)})` : ""} · Est. cost{" "}
                    {l.est_cost ? pesos(l.est_cost) : "—"} · Margin{" "}
                    {l.margin_pct ? `${l.margin_pct}%` : "—"}
                  </p>
                  {l.qty_packed || l.qty_shipped || l.qty_invoiced ? (
                    <p className="mt-0.5 text-muted-foreground">
                      Zoho: packed {l.qty_packed} · shipped {l.qty_shipped} · invoiced{" "}
                      {l.qty_invoiced} {l.uom}
                    </p>
                  ) : null}
                </div>
                <div className="whitespace-nowrap text-right">
                  <p className="font-bold">{pesos(l.line_total)}</p>
                  <p>
                    {l.quantity} {l.uom} × {pesos(l.rate)}
                  </p>
                  {l.order_in_box && l.boxes !== null ? (
                    <p className="text-muted-foreground">
                      {l.boxes} box{l.boxes === 1 ? "" : "es"}
                      {l.kg_per_box !== null ? ` × ${l.kg_per_box} kg` : ""}
                    </p>
                  ) : null}
                </div>
              </div>
            ))}
            <div className="mt-1 space-y-0.5 border-t border-border bg-warning/10 p-2 text-xs">
              <p className="flex justify-between">
                <span>Sub Total</span>
                <span>{pesos(o.sub_total)}</span>
              </p>
              <p className="flex justify-between">
                <span>Total Tax Amount</span>
                <span>{pesos(o.tax_total)}</span>
              </p>
              <p className="flex justify-between">
                <span>Shipping Charges</span>
                <span>{pesos(o.shipping)}</span>
              </p>
            </div>
            <p className="flex justify-between border-t border-border pt-2 text-xs font-bold">
              <span>
                Order total · {lines.length} line{lines.length === 1 ? "" : "s"}
              </span>
              <span>{pesos(o.total)}</span>
            </p>
          </Card>
          <Card title="Shipping & billing">
            <div className="grid gap-3 sm:grid-cols-2">
              <Pair name="Shipping address" value={o.shipping_address} />
              <Pair name="Billing address" value={o.billing_address} />
            </div>
          </Card>
          <Card title="Dates & fulfilment">
            <div className="grid gap-3 sm:grid-cols-2">
              <Pair name="Order date" value={o.order_date ? salesDate(o.order_date) : ""} />
              <Pair
                name="Delivery date"
                value={o.delivery_date ? salesDate(o.delivery_date) : ""}
              />
              <Pair name="Customer PO number" value={o.customer_po} />
              <Pair name="Fulfillment type" value={o.fulfillment_type} />
              <Pair name="Requirements for processing payment" value={o.payment_requirements} />
              <Pair name="Mode of transportation" value={o.transport_mode} />
              <Pair name="Notes" value={o.notes} />
            </div>
          </Card>
          <Card title="AR decisions">
            {o.decisions.length ? (
              <ul className="space-y-2 text-xs">
                {o.decisions.map((d) => {
                  const w = decisionWords(d);
                  return (
                    <li key={d.decision_id} className="border-b border-border pb-2 last:border-0">
                      <p>
                        <span className="font-semibold">{ACTION_LABEL[d.action]}</span> by{" "}
                        {d.decided_by} · {salesDate(d.decided_at, true)}
                      </p>
                      {d.reason ? <p className="text-muted-foreground">“{d.reason}”</p> : null}
                      <p
                        className={w.tone === "bad" ? "text-destructive" : "text-muted-foreground"}
                      >
                        {w.text}
                      </p>
                    </li>
                  );
                })}
              </ul>
            ) : (
              <p className="text-xs text-muted-foreground">No AR decision on this order yet.</p>
            )}
          </Card>
        </div>
        <div className="space-y-4">
          <Card title="Order context">
            <Row name="Channel" value={o.channel} />
            <Row name="Branch" value={o.branch} />
            <Row name="Warehouse" value={o.warehouse} />
            <Row name="Salesperson" value={o.salesperson} />
            <Row name="Created by" value={o.created_by} />
            {o.zoho_so_number ? <Row name="Zoho SO" value={o.zoho_so_number} /> : null}
          </Card>
          <Card title="Customer">
            <Row name="Customer" value={o.customer_name} />
            <Row name="Overdue balance" value={pesos(o.customer_ar.overdue_balance)} />
            <Row name="Total receivable" value={pesos(o.customer_ar.total_receivable)} />
            <Row name="Payment terms" value={o.payment_terms} />
            {o.recheck.status ? (
              <Row
                name="Last re-check"
                value={`${plain(o.recheck.status)}${o.recheck.checked_at ? ` · ${salesDate(o.recheck.checked_at, true)}` : ""}`}
              />
            ) : null}
            <p className="mt-2 text-[10px] text-primary">
              {o.customer_ar.as_of
                ? `Overdue balance as of ${salesDate(o.customer_ar.as_of, true)} (from the Sales Platform).`
                : "AR figures were not sent for this order."}
            </p>
          </Card>
          {o.release.released_at ? (
            <Card title="Released">
              <Row name="By" value={o.release.released_by} />
              <Row name="When" value={salesDate(o.release.released_at, true)} />
              <Row name="Reason" value={o.release.reason} />
              <Row
                name="From"
                value={o.release.source === "finance_hub" ? "Finance Hub" : plain(o.release.source)}
              />
            </Card>
          ) : null}
        </div>
      </div>

      <Dialog
        open={pending !== null}
        onOpenChange={(v) => (v || busy ? undefined : setPending(null))}
      >
        <DialogContent>
          <DialogHeader>
            <DialogTitle>
              {pending === "release"
                ? "Release this order?"
                : pending === "keep_on_hold"
                  ? "Keep this order on hold?"
                  : "Re-check the balance?"}
            </DialogTitle>
          </DialogHeader>
          <p className="text-sm">
            {o.so_number} · {o.customer_name} · {pesos(o.total)}
          </p>
          {needsReason ? (
            <label className="mt-2 block text-sm font-semibold">
              {pending === "release" ? "Reason" : "Note"} (sent to the Sales Platform and kept in
              the order&apos;s history)
              <textarea
                value={reason}
                onChange={(e) => setReason(e.target.value)}
                maxLength={300}
                rows={3}
                className="mt-1 w-full rounded-md border border-border bg-background p-2 text-sm font-normal"
                placeholder={
                  pending === "release"
                    ? "e.g. Customer paid the overdue invoices on Dec 14"
                    : "e.g. Waiting for the payment promised on Dec 20"
                }
              />
            </label>
          ) : (
            <p className="text-sm text-muted-foreground">
              The Sales Platform checks the customer&apos;s balance again and releases the order by
              itself if it is settled.
            </p>
          )}
          {error ? (
            <p role="alert" className="text-sm text-destructive">
              {error}
            </p>
          ) : null}
          <DialogFooter>
            <button
              type="button"
              disabled={busy}
              onClick={() => setPending(null)}
              className="rounded-md border border-border px-3 py-1.5 text-sm font-semibold"
            >
              Cancel
            </button>
            <button
              type="button"
              disabled={busy || (needsReason && reason.trim().length < 3)}
              onClick={run}
              className="rounded-md bg-primary px-3 py-1.5 text-sm font-semibold text-primary-foreground disabled:opacity-50"
            >
              {busy ? "Sending…" : pending ? ACTION_LABEL[pending] : ""}
            </button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </div>
  );
}
