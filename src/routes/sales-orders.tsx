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
import { getHandlerName, storedHandlerName } from "@/lib/handler-name";
import { canDo, pesos, salesDate, STATUS_LABEL } from "@/lib/sales-format";

// Sales orders on AR hold, from the RGF Sales Platform (salesplatform.rareglobalfood.com), laid out like its own
// Sales orders page: the list on the left (On hold (AR) by default), the order on the right. The AR team can do two
// things here: Release a held order (with a reason) or Re-check its balance; both are written back to the Sales
// Platform under the person's name. Edit, confirm and void stay in the Sales Platform.
export const Route = createFileRoute("/sales-orders")({
  head: () => ({ meta: [{ title: "Sales orders | Rare Global Food Finance Hub" }] }),
  component: SalesOrdersPage,
});

interface Line {
  item_name: string;
  sku: string;
  uom: string;
  quantity: number;
  rate: number;
  line_total: number;
  tax_name: string;
  est_cost: number;
  margin_pct: number;
}
interface SalesOrder {
  id: string;
  so_number: string;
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
  zoho_invoice_status: string;
  created_at: string;
  created_by: string;
  customer_po: string;
  fulfillment_type: string;
  payment_requirements: string;
  transport_mode: string;
  notes: string;
  shipping_address: string;
  billing_address: string;
  hold: {
    reason: string;
    held_at: string;
    held_by: string;
    threshold: number | null;
  };
  customer_ar: { overdue_balance: number | null; total_receivable: number | null; as_of: string };
  allowed_actions: string[] | null;
  lines?: Line[];
}
interface Answer {
  configured?: boolean;
  items?: SalesOrder[];
  total?: number | null;
  order?: SalesOrder;
  error?: string;
}
interface Attachment {
  name?: string;
  file_name?: string;
  fileName?: string;
}

async function load<T = Answer>(params: Record<string, string>): Promise<T> {
  const qs = new URLSearchParams(params);
  const who = storedHandlerName();
  if (who) qs.set("who", who);
  const r = await fetch(`/api/sales?${qs}`);
  const body = (await r.json().catch(() => ({}))) as T & { error?: string };
  if (!r.ok) throw new Error(body.error || "The Sales Platform could not be read");
  return body;
}

const FILTERS = [
  ["held", "On hold (AR)"],
  ["", "All"],
  ["for_approval", "For approval"],
  ["confirmed", "Confirmed"],
  ["delivered", "Delivered"],
  ["draft", "Draft"],
  ["void", "Void"],
] as const;

const statusWord = (s: string) => (STATUS_LABEL[s] ?? s.replace(/_/g, " ")).toUpperCase();
const zohoWord = (s: string) => (s ? s.replace(/_/g, " ") : "— Not sent to Zoho");

function SalesOrdersPage() {
  const [status, setStatus] = useState("held");
  const [q, setQ] = useState("");
  const [search, setSearch] = useState("");
  const [openId, setOpenId] = useState<string | null>(null);
  const params: Record<string, string> = { view: "orders" };
  if (status) params["status"] = status;
  if (search) params["q"] = search;
  const list = useQuery({ queryKey: ["sales", "orders", params], queryFn: () => load(params) });
  const items = list.data?.items ?? [];
  const first = items[0]?.id ?? null;
  useEffect(() => {
    if (!openId && first) setOpenId(first);
  }, [first, openId]);

  if (list.data?.configured === false)
    return (
      <AppShell title="Sales orders" subtitle="From the RGF Sales Platform">
        <section className="surface-card p-6">
          <h2 className="text-base font-bold">The Sales Platform is not connected yet</h2>
          <p className="mt-2 max-w-2xl text-sm text-muted-foreground">
            This page shows the Sales Platform&apos;s orders on AR hold. It starts working once the
            Sales team provides the integration key and the backend has SALES_API_URL and
            SALES_API_KEY set. Nothing else in the Finance Hub depends on it.
          </p>
        </section>
      </AppShell>
    );

  return (
    <AppShell
      title="Sales orders"
      subtitle="From the RGF Sales Platform · AR releases held orders or re-checks the balance"
      actions={<RefreshButton isFetching={list.isFetching} onRefresh={() => list.refetch()} />}
    >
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
            {list.isLoading
              ? "Loading…"
              : `${items.length ? `1–${items.length}` : "0"} of ${list.data?.total ?? items.length} orders`}
          </p>
          {list.isLoading ? <SkeletonRows rows={4} /> : null}
          {list.error ? (
            <p role="alert" className="p-3 text-sm text-destructive">
              Sales Platform unavailable: {list.error.message}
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
                    <span>{o.so_number}</span>
                    <span className={o.status === "void" ? "line-through" : ""}>
                      {pesos(o.total)}
                    </span>
                  </span>
                  <span className="mt-0.5 flex justify-between gap-2">
                    <span
                      className={`text-[10px] font-bold tracking-wider ${o.status === "held" ? "text-primary" : "text-muted-foreground"}`}
                    >
                      {statusWord(o.status)}
                    </span>
                    <span className="text-muted-foreground">
                      Delivery {o.delivery_date ? salesDate(o.delivery_date) : "—"}
                    </span>
                  </span>
                  <span className="mt-1 block">{o.customer_name}</span>
                  <span className="mt-2 block text-right text-[10px] capitalize text-muted-foreground">
                    {zohoWord(o.zoho_invoice_status)}
                  </span>
                </button>
              </li>
            ))}
            {!list.isLoading && !list.error && items.length === 0 ? (
              <li className="p-4 text-center text-sm text-muted-foreground">
                {status === "held" ? "No orders are on AR hold." : "No orders match."}
              </li>
            ) : null}
          </ul>
        </aside>
        {openId ? (
          <OrderPane key={openId} id={openId} />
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

type Pending = "release" | "recheck-balance" | null;
const statusName = (s: string | undefined) => (s ? (STATUS_LABEL[s] ?? s) : "updated");

function OrderPane({ id }: { id: string }) {
  const qc = useQueryClient();
  const detail = useQuery({
    queryKey: ["sales", "order", id],
    queryFn: () => load({ view: "order", id }),
  });
  const files = useQuery({
    queryKey: ["sales", "attachments", id],
    queryFn: () => load<{ items?: Attachment[] }>({ view: "attachments", id }),
  });
  const [pending, setPending] = useState<Pending>(null);
  const [reason, setReason] = useState("");
  const [busy, setBusy] = useState(false);
  const [note, setNote] = useState<{ ok: boolean; text: string } | null>(null);

  const o = detail.data?.order;
  if (detail.isLoading) return <SkeletonRows rows={6} />;
  if (detail.error || !o)
    return (
      <p role="alert" className="surface-card p-4 text-sm text-destructive">
        Sales Platform unavailable: {detail.error?.message ?? "order not found"}
      </p>
    );

  const run = async () => {
    if (!pending) return;
    const who = getHandlerName();
    if (!who) return;
    setBusy(true);
    try {
      const r = await fetch("/api/sales", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          action: pending,
          id: o.id,
          who,
          key: crypto.randomUUID(),
          ...(pending === "release" ? { reason: reason.trim() } : {}),
        }),
      });
      const body = (await r.json().catch(() => ({}))) as Answer;
      if (!r.ok) throw new Error(body.error || "The Sales Platform did not accept it");
      const now = body.order?.status;
      setNote({
        ok: true,
        text:
          pending === "release"
            ? `Released by ${who}. The order is now ${statusName(now)} in the Sales Platform.`
            : now === "held"
              ? "Balance re-checked. The order stays on hold."
              : `Balance re-checked. The order is now ${statusName(now)}.`,
      });
      setPending(null);
      setReason("");
      await qc.invalidateQueries({ queryKey: ["sales"] });
    } catch (err) {
      setNote({ ok: false, text: (err as Error).message });
      setPending(null);
    } finally {
      setBusy(false);
    }
  };

  const held = o.status === "held";
  const lines = o.lines ?? [];
  const attachments = files.data?.items ?? [];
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
            className={`text-[10px] font-bold tracking-wider ${held ? "text-primary" : "text-muted-foreground"}`}
          >
            {statusWord(o.status)}
          </span>
        </div>
        <div className="mt-3 flex flex-wrap gap-2">
          {canDo(o, "release") ? (
            <button
              type="button"
              onClick={() => setPending("release")}
              className="rounded-md border border-border px-3 py-1.5 text-xs font-semibold hover:bg-muted"
            >
              ✓ Release
            </button>
          ) : null}
          {canDo(o, "recheck-balance") ? (
            <button
              type="button"
              onClick={() => setPending("recheck-balance")}
              className="rounded-md border border-border px-3 py-1.5 text-xs font-semibold hover:bg-muted"
            >
              ⟳ Re-check balance
            </button>
          ) : null}
        </div>
        <div className="mt-3 flex flex-wrap gap-8">
          <Pair name="Created" value={salesDate(o.created_at || o.order_date, true)} />
          {o.hold.held_at ? <Pair name="Held" value={salesDate(o.hold.held_at, true)} /> : null}
        </div>
        {note ? (
          <p
            role="status"
            className={`mt-3 rounded-md px-3 py-2 text-sm ${note.ok ? "bg-success/10 text-success" : "bg-destructive/10 text-destructive"}`}
          >
            {note.text}
          </p>
        ) : null}
      </section>

      {held || o.hold.reason ? (
        <Card title="Why it is on hold">
          <div className="rounded-md border-l-4 border-primary bg-warning/15 p-3 text-xs">
            <p className="font-bold uppercase text-primary">
              {o.hold.reason ||
                `Held automatically — overdue balance of ${pesos(o.customer_ar.overdue_balance)}`}
            </p>
            {o.hold.held_by || o.hold.held_at ? (
              <p className="mt-1 text-primary">
                Triggered{o.hold.held_by ? ` when ${o.hold.held_by} pressed Confirm` : ""}
                {o.hold.held_at ? ` · ${salesDate(o.hold.held_at, true)}` : ""}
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
                key={`${l.sku}-${i}`}
                className="flex justify-between gap-4 border-t border-border py-2 text-xs"
              >
                <div>
                  <p className="font-bold uppercase">{l.item_name}</p>
                  {l.sku ? (
                    <span className="mt-1 inline-block rounded-full bg-muted px-2 text-[10px]">
                      SKU {l.sku}
                    </span>
                  ) : null}
                  <p className="mt-1 text-muted-foreground">
                    {l.tax_name || "No tax"} · Est. cost {l.est_cost ? pesos(l.est_cost) : "—"} ·
                    Margin {l.margin_pct ? `${l.margin_pct}%` : "—"}
                  </p>
                </div>
                <div className="whitespace-nowrap text-right">
                  <p className="font-bold">{pesos(l.line_total)}</p>
                  <p>
                    {l.quantity} {l.uom} × {pesos(l.rate)}
                  </p>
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
              <Pair name="Order date" value={salesDate(o.order_date)} />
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
          <Card title="Attachments">
            {attachments.length ? (
              <ul className="text-xs">
                {attachments.map((f, i) => (
                  <li key={i}>{f.name || f.file_name || f.fileName}</li>
                ))}
              </ul>
            ) : (
              <p className="text-xs text-muted-foreground">
                Attachments can be added once this order is confirmed and sent to Zoho.
              </p>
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
          </Card>
          <Card title="Customer">
            <Row name="Customer" value={o.customer_name} />
            <Row name="Overdue balance" value={pesos(o.customer_ar.overdue_balance)} />
            <Row name="Total receivable" value={pesos(o.customer_ar.total_receivable)} />
            <Row name="Payment terms" value={o.payment_terms} />
            <p className="mt-2 text-[10px] text-primary">
              {o.customer_ar.as_of
                ? `Overdue balance as of ${salesDate(o.customer_ar.as_of, true)} (last order check).`
                : "AR figures were not recorded for this order."}
            </p>
          </Card>
        </div>
      </div>

      <Dialog
        open={pending !== null}
        onOpenChange={(v) => (v || busy ? undefined : setPending(null))}
      >
        <DialogContent>
          <DialogHeader>
            <DialogTitle>
              {pending === "release" ? "Release this order?" : "Re-check the balance?"}
            </DialogTitle>
          </DialogHeader>
          <p className="text-sm">
            {o.so_number} · {o.customer_name} · {pesos(o.total)}
          </p>
          {pending === "release" ? (
            <label className="mt-2 block text-sm font-semibold">
              Reason (recorded in the Sales Platform)
              <textarea
                value={reason}
                onChange={(e) => setReason(e.target.value)}
                maxLength={300}
                rows={3}
                className="mt-1 w-full rounded-md border border-border bg-background p-2 text-sm font-normal"
                placeholder="e.g. Customer paid the overdue invoices on Dec 14"
              />
            </label>
          ) : (
            <p className="text-sm text-muted-foreground">
              The Sales Platform checks the customer&apos;s balance again and releases the order by
              itself if it is settled.
            </p>
          )}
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
              disabled={busy || (pending === "release" && reason.trim().length < 3)}
              onClick={run}
              className="rounded-md bg-primary px-3 py-1.5 text-sm font-semibold text-primary-foreground disabled:opacity-50"
            >
              {busy ? "Sending…" : pending === "release" ? "Release" : "Re-check balance"}
            </button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </div>
  );
}
