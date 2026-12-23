import { useState, type ReactNode } from "react";
import { createFileRoute, Link, notFound } from "@tanstack/react-router";
import { keepPreviousData, useQuery } from "@tanstack/react-query";
import {
  ChevronDown,
  Download,
  ExternalLink,
  Paperclip,
  Plus,
  Printer,
  RefreshCw,
  X,
} from "lucide-react";
import { AppShell } from "@/components/AppShell";
import { SkeletonRows } from "@/components/collections/Skeleton";
import {
  frequency,
  money,
  listCsv,
  moduleDef,
  scheduleNotice,
  statusLabel,
  statusText,
  statusTone,
  viewLabel,
  zDate,
  zohoLink,
  zohoNewLink,
  type Col,
  type ModuleDef,
  type ScheduleAttention,
} from "@/lib/purchases-modules";

// Purchases, laid out like Rare Global Food's own Zoho Books Purchases (Prince, 21 Dec: "I want same"): Zoho's left
// submenu, "All Bills ▾" views, Zoho's list columns, the bills summary bar, the split view with the record on the right.
// Read only: records are created and changed in Zoho ("+ New" and "Open in Zoho" go there). Data: rgf-purchases' copy.
export const Route = createFileRoute("/purchases/$module")({
  head: ({ params }) => ({
    meta: [
      {
        title: `${moduleDef(params.module)?.label ?? "Purchases"} | Rare Global Food Finance Hub`,
      },
    ],
  }),
  loader: ({ params }) => {
    if (!moduleDef(params.module)) throw notFound();
  },
  component: PurchasesPage,
});

type Rec = Record<string, unknown>;
interface ListAnswer {
  configured?: boolean;
  total?: number;
  items?: Rec[];
  statuses?: { status: string | null; count: number }[];
}
interface Ref {
  id: number;
  number: string | null;
  date: string | null;
  status: string | null;
  total: string | null;
  amount_applied?: string | null;
}
interface Detail {
  record: Rec;
  vendor?: { id: number; name: string; email: string | null } | null;
  lines?: Rec[];
  bills?: Ref[];
  purchase_orders?: Ref[];
  receives?: Ref[];
  payments?: Ref[];
  credits?: Ref[];
  contacts?: Rec[];
  addresses?: Rec[];
  bank_accounts?: Rec[];
  synced_at?: string | null;
}
interface Transactions {
  modules: Record<string, { count: number; recent: Ref[] }>;
  open_bills_balance: string;
}
interface BillsSummary {
  total_outstanding: string;
  due_today: string;
  due_within_30_days: string;
  overdue: string;
}

async function load<T>(params: Record<string, string>): Promise<T> {
  const r = await fetch(`/api/purchases?${new URLSearchParams(params)}`);
  const body = (await r.json().catch(() => ({}))) as T & { error?: string };
  if (!r.ok) throw new Error(body.error || "Purchases could not be read");
  return body;
}

const str = (v: unknown): string => (v === null || v === undefined ? "" : String(v));
const PER_PAGE = 25; // Zoho's default page size
const LINK = "text-[#2b6cd5] hover:underline";

function PurchasesPage() {
  const { module } = Route.useParams();
  const def = moduleDef(module)!;
  // The submenu (Vendors, Expenses, ...) is in the side menu under Purchases, as in Zoho Books.
  return (
    <AppShell
      title={def.label}
      subtitle="Purchases: read-only copy of Zoho Books, updated when records change in Zoho"
    >
      <ScheduleBanner />
      <ModuleView key={def.id} def={def} />
    </AppShell>
  );
}

/** Shown only when a nightly catch-up or weekly check stopped (Zoho budget used up, or an error). */
function ScheduleBanner() {
  const status = useQuery({
    queryKey: ["purchases", "status"],
    queryFn: () => load<{ schedule?: { attention?: ScheduleAttention[] } }>({ view: "status" }),
    staleTime: 300000,
    retry: false,
  });
  const notice = scheduleNotice(status.data?.schedule?.attention);
  if (!notice) return null;
  return (
    <div
      role="status"
      className={`mb-4 rounded-lg border px-4 py-2.5 text-sm ${notice.tone === "danger" ? "border-destructive/30 bg-destructive/10 text-destructive" : "border-warning/40 bg-warning-soft text-warning-strong"}`}
    >
      {notice.text}
    </div>
  );
}

function ModuleView({ def }: { def: ModuleDef }) {
  const [status, setStatus] = useState("");
  const [q, setQ] = useState("");
  const [search, setSearch] = useState("");
  const [sort, setSort] = useState("");
  const [page, setPage] = useState(1);
  const [openId, setOpenId] = useState<number | null>(null);

  const params: Record<string, string> = {
    view: "list",
    module: def.id,
    page: String(page),
    per_page: String(PER_PAGE),
  };
  if (status) params["status"] = status;
  if (search) params["q"] = search;
  if (sort) params["sort"] = sort;
  const list = useQuery({
    queryKey: ["purchases", params],
    queryFn: () => load<ListAnswer>(params),
    placeholderData: keepPreviousData,
  });
  const summary = useQuery({
    queryKey: ["purchases", "summary"],
    queryFn: () => load<BillsSummary>({ view: "summary" }),
    enabled: def.id === "bills",
  });
  const items = list.data?.items ?? [];
  const total = list.data?.total ?? 0;
  const from = total ? (page - 1) * PER_PAGE + 1 : 0;
  const to = Math.min(page * PER_PAGE, total);
  const counts = new Map((list.data?.statuses ?? []).map((s) => [s.status ?? "", s.count]));
  const views = [
    ...def.views.filter((v) => counts.has(v)),
    ...[...counts.keys()].filter((v) => v && !def.views.includes(v)),
  ];

  if (list.data?.configured === false)
    return (
      <section className="surface-card p-6">
        <h2 className="text-base font-bold">Purchases is not connected yet</h2>
        <p className="mt-2 max-w-2xl text-sm text-muted-foreground">
          The Finance Hub needs PURCHASES_URL and PURCHASES_API_KEY (the same key as
          rgf-purchases&apos; SERVICE_API_KEY).
        </p>
      </section>
    );

  const resetTo = (fn: () => void) => {
    fn();
    setPage(1);
    setOpenId(null);
  };

  const viewPicker = (
    <label className="relative inline-flex items-center">
      <select
        aria-label="View"
        value={status}
        onChange={(e) => resetTo(() => setStatus(e.target.value))}
        className="max-w-full cursor-pointer appearance-none truncate bg-transparent pr-6 text-lg font-semibold"
      >
        <option value="">{def.allLabel}</option>
        {views.map((v) => (
          <option key={v} value={v}>
            {viewLabel(def, v)} ({counts.get(v)})
          </option>
        ))}
      </select>
      <ChevronDown className="pointer-events-none absolute right-0 h-4 w-4 text-[#2b6cd5]" />
    </label>
  );

  const searchBox = (
    <form
      onSubmit={(e) => {
        e.preventDefault();
        resetTo(() => setSearch(q.trim()));
      }}
    >
      <input
        value={q}
        onChange={(e) => setQ(e.target.value)}
        placeholder={`Search in ${def.label}`}
        maxLength={80}
        aria-label={`Search in ${def.label}`}
        className="h-8 w-full rounded-md border border-border bg-background px-3 text-sm"
      />
    </form>
  );

  const pager = (
    <div className="flex items-center justify-end gap-3 border-t border-border px-4 py-2 text-xs text-muted-foreground">
      <span>{list.isLoading ? "Loading…" : `${from} - ${to} of ${total}`}</span>
      <button
        type="button"
        disabled={page <= 1}
        onClick={() => setPage((p) => p - 1)}
        aria-label="Previous page"
        className="rounded border border-border px-2 py-0.5 disabled:opacity-40"
      >
        ‹
      </button>
      <button
        type="button"
        disabled={to >= total}
        onClick={() => setPage((p) => p + 1)}
        aria-label="Next page"
        className="rounded border border-border px-2 py-0.5 disabled:opacity-40"
      >
        ›
      </button>
    </div>
  );

  const toolbar = (
    <div className="flex shrink-0 items-center gap-2">
      {openId === null ? (
        <ExportButton def={def} filters={{ status, q: search, sort }} total={total} />
      ) : null}
      <button
        type="button"
        onClick={() => list.refetch()}
        aria-label="Refresh"
        title="Refresh"
        className="rounded-md border border-border p-1.5 hover:bg-muted"
      >
        <RefreshCw className={`h-4 w-4 ${list.isFetching ? "animate-spin" : ""}`} />
      </button>
      <a
        href={zohoNewLink(def)}
        target="_blank"
        rel="noreferrer"
        title="New records are created in Zoho Books"
        className={`flex items-center gap-1 rounded-md bg-[#2b6cd5] py-1.5 text-sm font-medium text-white hover:bg-[#2459b0] ${openId === null ? "px-3" : "px-2"}`}
      >
        <Plus className="h-4 w-4" />
        {openId === null ? " New" : null}
      </a>
    </div>
  );

  if (openId !== null)
    return (
      <div className="grid min-w-0 gap-0 overflow-hidden rounded-lg bg-card shadow-sm xl:grid-cols-[330px_minmax(0,1fr)]">
        <aside className="min-w-0 border-r border-border">
          <div className="flex items-center justify-between gap-2 border-b border-border px-3 py-3">
            <div className="min-w-0 truncate">{viewPicker}</div>
            {toolbar}
          </div>
          <div className="border-b border-border p-2">{searchBox}</div>
          <ul className="max-h-[72vh] divide-y divide-border overflow-y-auto">
            {items.map((r) => (
              <NarrowItem
                key={str(r["id"])}
                def={def}
                r={r}
                active={openId === Number(r["id"])}
                onOpen={() => setOpenId(Number(r["id"]))}
              />
            ))}
          </ul>
          {pager}
        </aside>
        <RecordPane key={openId} def={def} id={openId} onClose={() => setOpenId(null)} />
      </div>
    );

  return (
    <section className="min-w-0 overflow-hidden rounded-lg bg-card shadow-sm">
      <div className="flex flex-wrap items-center justify-between gap-3 px-4 py-3">
        {viewPicker}
        <div className="flex items-center gap-2">
          <div className="w-64">{searchBox}</div>
          {toolbar}
        </div>
      </div>
      {def.id === "bills" && summary.data ? <SummaryBar s={summary.data} /> : null}
      {list.error ? (
        <p role="alert" className="px-4 pb-3 text-sm text-destructive">
          {list.error.message}
        </p>
      ) : null}
      <div className="overflow-x-auto">
        <table className="w-full text-[13px]">
          <thead>
            <tr className="border-y border-border text-left text-[11px] font-semibold uppercase tracking-wide text-muted-foreground">
              {def.cols.map((c) => (
                <th
                  key={c.key}
                  className={`px-2.5 py-2.5 align-bottom leading-tight ${c.label.length > 14 ? "min-w-[88px]" : "whitespace-nowrap"} ${c.kind === "money" || c.kind === "number" ? "text-right" : ""} ${c.kind === "dot" ? "text-center" : ""}`}
                >
                  {c.sortable ? (
                    <button
                      type="button"
                      onClick={() =>
                        resetTo(() => setSort((s) => (s === c.key ? `-${c.key}` : c.key)))
                      }
                      className="uppercase hover:text-foreground"
                    >
                      {c.label}
                      {sort === c.key ? " ▲" : sort === `-${c.key}` ? " ▼" : ""}
                    </button>
                  ) : (
                    c.label
                  )}
                </th>
              ))}
            </tr>
          </thead>
          <tbody className="divide-y divide-border">
            {items.map((r) => (
              <tr
                key={str(r["id"])}
                onClick={() => setOpenId(Number(r["id"]))}
                className="cursor-pointer hover:bg-muted/40"
              >
                {def.cols.map((c) => (
                  <td key={c.key} className={`px-2.5 py-2.5 align-top ${cellWidth(c)}`}>
                    <Cell col={c} row={r} />
                  </td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
        {list.isLoading ? <SkeletonRows rows={8} /> : null}
        {!list.isLoading && items.length === 0 ? (
          <p className="p-8 text-center text-sm text-muted-foreground">
            {search || status
              ? "No records match."
              : "Nothing here yet. Records appear once they are imported from Zoho Books or change there."}
          </p>
        ) : null}
      </div>
      {pager}
    </section>
  );
}

/** Zoho's column widths: dates, numbers and amounts on one line; names wrap at about two lines. */
const EXPORT_MAX = 10_000;

/** Zoho's Export: the whole list as it is filtered and sorted now, from the Finance Hub's copy (no Zoho calls). */
function ExportButton({
  def,
  filters,
  total,
}: {
  def: ModuleDef;
  filters: { status: string; q: string; sort: string };
  total: number;
}) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const run = async () => {
    setBusy(true);
    setError(null);
    try {
      const rows: Rec[] = [];
      for (let page = 1; rows.length < Math.min(total, EXPORT_MAX); page++) {
        const params: Record<string, string> = {
          view: "list",
          module: def.id,
          page: String(page),
          per_page: "200",
        };
        if (filters.status) params["status"] = filters.status;
        if (filters.q) params["q"] = filters.q;
        if (filters.sort) params["sort"] = filters.sort;
        const got = (await load<ListAnswer>(params)).items ?? [];
        rows.push(...got);
        if (got.length < 200) break;
      }
      const blob = new Blob([listCsv(def, rows.slice(0, EXPORT_MAX))], {
        type: "text/csv;charset=utf-8",
      });
      const a = document.createElement("a");
      a.href = URL.createObjectURL(blob);
      a.download = `${def.label} ${new Date().toISOString().slice(0, 10)}.csv`;
      a.click();
      URL.revokeObjectURL(a.href);
    } catch (e) {
      setError(e instanceof Error ? e.message : "Export failed");
    } finally {
      setBusy(false);
    }
  };
  return (
    <button
      type="button"
      onClick={run}
      disabled={busy || total === 0}
      title={
        error ??
        (total > EXPORT_MAX
          ? `Exports the first ${EXPORT_MAX.toLocaleString()} rows of this list`
          : "Export this list as CSV (opens in Excel)")
      }
      className={`flex items-center gap-1 rounded-md border px-2.5 py-1.5 text-xs font-medium hover:bg-muted disabled:opacity-50 ${error ? "border-destructive text-destructive" : "border-border"}`}
    >
      <Download className="h-3.5 w-3.5" />
      {busy ? "Exporting…" : error ? "Export failed" : "Export"}
    </button>
  );
}

function cellWidth(c: Col): string {
  if (c.kind === "money" || c.kind === "number") return "whitespace-nowrap text-right";
  if (c.kind === "date") return "whitespace-nowrap";
  // Long statuses ("PENDING APPROVAL", "OVERDUE BY 7 DAYS") may take two lines on a laptop screen.
  if (c.kind === "status") return "min-w-[84px] max-w-[130px]";
  if (c.kind === "dot") return "text-center";
  if (c.key === "branch_name") return "min-w-[108px] max-w-[160px]";
  if (c.kind === "link") return "min-w-[76px] max-w-[170px] break-words";
  return "min-w-[92px] max-w-[190px] break-words";
}

function SummaryBar({ s }: { s: BillsSummary }) {
  const cell = (label: string, value: string, tone = "") => (
    <div className="px-5 py-1">
      <p className="text-sm text-muted-foreground">{label}</p>
      <p className={`mt-1 text-base font-medium ${tone}`}>{money(value) || "PHP0.00"}</p>
    </div>
  );
  return (
    <div className="mx-4 mb-3 grid gap-2 rounded-lg bg-muted/40 py-3 sm:grid-cols-4 sm:divide-x sm:divide-border">
      {cell("Total Outstanding Payables", s.total_outstanding)}
      {cell("Due Today", s.due_today, "text-amber-600")}
      {cell("Due Within 30 Days", s.due_within_30_days)}
      {cell("OverDue Bills", s.overdue)}
    </div>
  );
}

const TONE = {
  info: "text-[#2b6cd5]",
  ok: "text-emerald-600",
  warn: "text-orange-500",
  bad: "text-red-500",
  muted: "text-muted-foreground",
} as const;

function StatusText({ s, overdue }: { s: string; overdue?: number | null }) {
  if (!s && !overdue) return null;
  return (
    <span className={`text-[12px] font-medium uppercase ${TONE[statusTone(s, overdue)]}`}>
      {statusText(s, overdue)}
    </span>
  );
}

function Cell({ col, row }: { col: Col; row: Rec }) {
  const v = row[col.key];
  const sym = str(row["currency_symbol"]) || null;
  switch (col.kind) {
    case "money":
      return <>{money(str(v), sym)}</>;
    case "number":
      return (
        <>
          {v === null || v === undefined
            ? ""
            : Number(v).toLocaleString("en-PH", { minimumFractionDigits: 2 })}
        </>
      );
    case "date":
      return <>{zDate(str(v))}</>;
    case "status":
      return (
        <StatusText
          s={str(v)}
          overdue={typeof row["overdue_days"] === "number" ? row["overdue_days"] : null}
        />
      );
    case "dot":
      return (
        <span
          aria-label={v ? "Yes" : "No"}
          className={`inline-block h-2 w-2 rounded-full ${v ? "bg-[#2b6cd5]" : "bg-muted-foreground/25"}`}
        />
      );
    case "link":
      return <span className={LINK}>{str(v) || "—"}</span>;
    default:
      if (col.key === "recurrence_frequency")
        return <>{frequency(Number(row["repeat_every"]) || null, str(v))}</>;
      return <>{str(v) || (col.key === "next_date" ? "--" : "")}</>;
  }
}

function NarrowItem({
  def,
  r,
  active,
  onOpen,
}: {
  def: ModuleDef;
  r: Rec;
  active: boolean;
  onOpen: () => void;
}) {
  const name =
    def.id === "vendors" ? str(r["contact_name"]) : str(r["vendor_name"]) || str(r[def.titleKey]);
  const amount = def.amountKey ? r[def.amountKey] : null;
  const line = (def.listLine ?? [])
    .map((k) => (k.endsWith("date") ? zDate(str(r[k])) : str(r[k])))
    .filter(Boolean)
    .join(" • ");
  return (
    <li>
      <button
        type="button"
        onClick={onOpen}
        aria-current={active}
        className={`block w-full px-3 py-2.5 text-left text-[13px] hover:bg-muted/50 ${active ? "bg-[#eef3fc]" : ""}`}
      >
        <span className="flex justify-between gap-2">
          <span className="truncate font-medium">{name || "—"}</span>
          <span className="whitespace-nowrap">
            {def.id === "purchase_receives"
              ? str(amount)
              : money(str(amount), str(r["currency_symbol"]) || null)}
          </span>
        </span>
        {line ? <span className="mt-0.5 block text-xs text-muted-foreground">{line}</span> : null}
        {r["status"] ? (
          <span className="mt-0.5 block">
            <StatusText
              s={str(r["status"])}
              overdue={typeof r["overdue_days"] === "number" ? r["overdue_days"] : null}
            />
          </span>
        ) : null}
      </button>
    </li>
  );
}

function RecordPane({ def, id, onClose }: { def: ModuleDef; id: number; onClose: () => void }) {
  const detail = useQuery({
    queryKey: ["purchases", "record", def.id, id],
    queryFn: () => load<Detail>({ view: "record", module: def.id, id: String(id) }),
  });
  const d = detail.data;
  const r = d?.record ?? {};
  const link = zohoLink(def, str(r["zoho_id"]));
  const title =
    def.id === "expenses"
      ? "Expense Details"
      : str(r[def.titleKey]) || (detail.isLoading ? "…" : "—");
  return (
    <section className="min-w-0">
      <header className="flex items-start justify-between gap-3 border-b border-border px-5 py-3">
        <div className="min-w-0">
          {r["branch_name"] ? (
            <p className="text-xs text-muted-foreground">Branch: {str(r["branch_name"])}</p>
          ) : null}
          <h2 className="truncate text-xl font-semibold">{title}</h2>
        </div>
        <div className="flex items-center gap-2 print:hidden">
          {d ? (
            <button
              type="button"
              onClick={() => window.print()}
              title="PDF / Print"
              aria-label="PDF / Print"
              className="rounded-md border border-border p-1.5 hover:bg-muted"
            >
              <Printer className="h-4 w-4" />
            </button>
          ) : null}
          {link ? (
            <a
              href={link}
              target="_blank"
              rel="noreferrer"
              className="flex items-center gap-1 rounded-md border border-border px-3 py-1.5 text-xs font-medium hover:bg-muted"
            >
              Open in Zoho <ExternalLink className="h-3.5 w-3.5" />
            </a>
          ) : null}
          <button
            type="button"
            onClick={onClose}
            aria-label="Close"
            className="rounded-md p-1.5 hover:bg-muted"
          >
            <X className="h-4 w-4 text-red-500" />
          </button>
        </div>
      </header>
      {detail.isLoading ? <SkeletonRows rows={6} /> : null}
      {detail.error ? (
        <p role="alert" className="p-4 text-sm text-destructive">
          {detail.error.message}
        </p>
      ) : null}
      {d ? (
        <div className="pur-print max-h-[78vh] space-y-4 overflow-y-auto bg-muted/20 p-5">
          <style>{PRINT_CSS}</style>
          {def.id === "vendors" ? (
            <VendorBody d={d} />
          ) : def.id === "expenses" ? (
            <ExpenseBody d={d} />
          ) : (
            <DocumentBody def={def} d={d} />
          )}
          <div className="space-y-4 print:hidden">
            <Attachments r={r} link={link} />
            <History r={r} />
          </div>
          <p className="text-[11px] text-muted-foreground">
            Copy of Zoho Books{d.synced_at ? `, synced ${zDate(d.synced_at)}` : ""}. Changes are
            made in Zoho.
            {r["deleted_in_zoho"] ? " This record was deleted in Zoho." : ""}
          </p>
        </div>
      ) : null}
    </section>
  );
}

// PDF / Print prints only the record (the document card), as Zoho's PDF view does.
const PRINT_CSS = `@media print {
  body * { visibility: hidden !important; }
  .pur-print, .pur-print * { visibility: visible !important; }
  .pur-print { position: absolute; inset: 0 auto auto 0; width: 100%; max-height: none !important;
    overflow: visible !important; background: white !important; padding: 0 !important; }
}`;

interface Attachment {
  file_name: string;
  file_type?: string | null;
  size?: string | null;
  uploaded_on?: string | null;
}
interface HistoryEvent {
  at: string;
  what: string;
  by?: string | null;
}

/** Zoho's attachments (paperclip): names and sizes here; the files open in Zoho. */
function Attachments({ r, link }: { r: Rec; link: string | null }) {
  const files = (Array.isArray(r["attachments"]) ? r["attachments"] : []) as Attachment[];
  if (!files.length) return null;
  return (
    <Collapse title="Attachments" count={files.length}>
      <ul className="divide-y divide-border text-sm">
        {files.map((f, i) => (
          <li key={`${f.file_name}-${i}`} className="flex items-center gap-2 py-1.5">
            <Paperclip className="h-3.5 w-3.5 shrink-0 text-muted-foreground" />
            <span className="min-w-0 flex-1 truncate">{f.file_name}</span>
            <span className="shrink-0 text-xs text-muted-foreground">
              {[f.size, f.uploaded_on].filter(Boolean).join(" · ")}
            </span>
          </li>
        ))}
      </ul>
      {link ? (
        <p className="mt-1 text-xs text-muted-foreground">
          To view or download a file,{" "}
          <a href={link} target="_blank" rel="noreferrer" className={LINK}>
            open the record in Zoho
          </a>
          .
        </p>
      ) : null}
    </Collapse>
  );
}

function when(at: string): string {
  const date = zDate(at);
  const time = /T(\d{2}):(\d{2})/.exec(at);
  if (!time) return date;
  const h = Number(time[1]);
  return `${date}, ${h % 12 === 0 ? 12 : h % 12}:${time[2]} ${h < 12 ? "AM" : "PM"}`;
}

/** Zoho's history, from the record itself: created, submitted, approvals, last change. */
function History({ r }: { r: Rec }) {
  const events = (Array.isArray(r["history"]) ? r["history"] : []) as HistoryEvent[];
  if (!events.length) return null;
  return (
    <Collapse title="History" count={events.length}>
      <ol className="space-y-2 border-l border-border pl-4 text-sm">
        {events.map((e, i) => (
          <li key={`${e.at}-${i}`} className="relative">
            <span className="absolute -left-[21px] top-1.5 h-2 w-2 rounded-full bg-[#2b6cd5]" />
            <span className="font-medium">{e.what}</span>
            {e.by ? <span className="text-muted-foreground"> by {e.by}</span> : null}
            <span className="block text-xs text-muted-foreground">{when(e.at)}</span>
          </li>
        ))}
      </ol>
    </Collapse>
  );
}

function Approval({ r }: { r: Rec }) {
  if (!r["submitted_by"] && !r["approved_by"]) return null;
  return (
    <p className="flex flex-wrap gap-4 text-xs text-muted-foreground">
      {r["submitted_by"] ? (
        <span>
          Submitted by:{" "}
          <span className="font-medium text-foreground">{str(r["submitted_by"])}</span>
        </span>
      ) : null}
      {r["approved_by"] ? (
        <span>
          Approved by: <span className="font-medium text-foreground">{str(r["approved_by"])}</span>
        </span>
      ) : null}
    </p>
  );
}

function Collapse({
  title,
  count,
  children,
}: {
  title: string;
  count: number;
  children: ReactNode;
}) {
  const [open, setOpen] = useState(false);
  if (!count) return null;
  return (
    <div className="rounded-md border border-border bg-card">
      <button
        type="button"
        onClick={() => setOpen((o) => !o)}
        className="flex w-full items-center justify-between px-4 py-2.5 text-sm"
      >
        <span>
          {title} <span className="text-[#2b6cd5]">{count}</span>
        </span>
        <ChevronDown className={`h-4 w-4 transition-transform ${open ? "rotate-180" : ""}`} />
      </button>
      {open ? <div className="border-t border-border px-4 py-2">{children}</div> : null}
    </div>
  );
}

function RefTable({ refs, to, applied = false }: { refs: Ref[]; to: string; applied?: boolean }) {
  return (
    <table className="w-full text-sm">
      <tbody className="divide-y divide-border">
        {refs.map((x) => (
          <tr key={x.id}>
            <td className="py-1.5">
              <Link to="/purchases/$module" params={{ module: to }} className={LINK}>
                {x.number || "—"}
              </Link>
            </td>
            <td className="py-1.5 text-muted-foreground">{zDate(x.date)}</td>
            <td className="py-1.5">{x.status ? <StatusText s={x.status} /> : null}</td>
            <td className="py-1.5 text-right">
              {applied && x.amount_applied ? money(x.amount_applied) : money(x.total)}
            </td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}

function KV({ rows }: { rows: [string, ReactNode][] }) {
  const shown = rows.filter(([, v]) => v !== "" && v !== null && v !== undefined);
  return (
    <dl className="space-y-1.5 text-sm">
      {shown.map(([k, v]) => (
        <div key={k} className="grid grid-cols-[150px_1fr] gap-3">
          <dt className="text-xs uppercase text-muted-foreground">{k}</dt>
          <dd>{v}</dd>
        </div>
      ))}
    </dl>
  );
}

const DOC_TITLE: Record<string, string> = {
  purchase_orders: "Purchase Order",
  purchase_receives: "Purchase Receive",
  bills: "Bill",
  vendor_payments: "Payments Made",
  vendor_credits: "Vendor Credit",
  recurring_expenses: "Recurring Expense",
  recurring_bills: "Recurring Bill",
};

function DocumentBody({ def, d }: { def: ModuleDef; d: Detail }) {
  const r = d.record;
  const sym = str(r["currency_symbol"]) || null;
  const m = (v: unknown) => money(str(v), sym);
  const withholding = (Array.isArray(r["withholding"]) ? r["withholding"] : []) as {
    name: string;
    percentage?: number | null;
    amount: number;
  }[];
  const customFields = (Array.isArray(r["custom_fields"]) ? r["custom_fields"] : []) as {
    label: string;
    value: unknown;
  }[];
  const vendorAddress = (Array.isArray(r["vendor_address"]) ? r["vendor_address"] : []) as string[];
  const deliveryAddress = (
    Array.isArray(r["delivery_address"]) ? r["delivery_address"] : []
  ) as string[];
  const isPO = def.id === "purchase_orders";
  const isReceive = def.id === "purchase_receives";
  const isPayment = def.id === "vendor_payments";
  const recurring = def.id.startsWith("recurring");

  const headline = isPayment
    ? ["Amount Paid", m(r["amount"])]
    : def.id === "bills"
      ? ["Balance Due", m(r["balance"])]
      : def.id === "vendor_credits"
        ? ["Credits Remaining", m(r["balance"])]
        : isReceive
          ? null
          : ["Total", m(r["total"] ?? r["amount"])];

  return (
    <>
      <Approval r={r} />
      <Collapse title="Purchase Orders" count={d.purchase_orders?.length ?? 0}>
        <RefTable refs={d.purchase_orders ?? []} to="purchase_orders" />
      </Collapse>
      <Collapse title="Receives" count={d.receives?.length ?? 0}>
        <RefTable refs={d.receives ?? []} to="purchase_receives" />
      </Collapse>
      <Collapse title="Bills" count={d.bills?.length ?? 0}>
        <RefTable refs={d.bills ?? []} to="bills" applied={!isPO} />
      </Collapse>
      <Collapse title="Payments Made" count={d.payments?.length ?? 0}>
        <RefTable refs={d.payments ?? []} to="vendor_payments" applied />
      </Collapse>
      <Collapse title="Credits Applied" count={d.credits?.length ?? 0}>
        <RefTable refs={d.credits ?? []} to="vendor_credits" applied />
      </Collapse>

      <article className="rounded-md border border-border bg-white p-6 text-[#222] shadow-sm">
        <div className="flex flex-wrap items-start justify-between gap-4">
          <div>
            <p className="text-2xl font-light uppercase tracking-wide">
              {DOC_TITLE[def.id] ?? def.label}
            </p>
            <p className="mt-1 text-sm">
              {isPO
                ? "Purchase Order# "
                : isReceive
                  ? "Receive# "
                  : isPayment
                    ? "Payment# "
                    : recurring
                      ? ""
                      : "# "}
              <span className="font-semibold">{str(r[def.titleKey])}</span>
            </p>
            {r["status"] ? (
              <div className="mt-3 space-y-1 border-l-2 border-amber-400 pl-3 text-sm">
                <p>
                  <span className="inline-block w-16 text-muted-foreground">
                    {isReceive ? "Receive" : "Status"}
                  </span>
                  <StatusText
                    s={str(r["status"])}
                    overdue={typeof r["overdue_days"] === "number" ? r["overdue_days"] : null}
                  />
                </p>
                {r["billed_status"] || isReceive || isPO ? (
                  <p>
                    <span className="inline-block w-16 text-muted-foreground">Bill</span>
                    <span className="text-xs">
                      {statusLabel(str(r["billed_status"])) || "Yet to be billed"}
                    </span>
                  </p>
                ) : null}
              </div>
            ) : null}
          </div>
          {headline ? (
            <div
              className={`rounded px-5 py-3 text-right ${isPayment ? "bg-emerald-600 text-white" : "bg-muted/40"}`}
            >
              <p className="text-xs">{headline[0]}</p>
              <p className="text-xl font-semibold">{headline[1] || "PHP0.00"}</p>
            </div>
          ) : null}
        </div>

        <div className="mt-6 grid gap-6 sm:grid-cols-2">
          <KV
            rows={[
              [isPayment ? "Paid To" : "Vendor", d.vendor?.name ?? ""],
              [isPO ? "Order Date" : isPayment ? "Payment Date" : "Date", zDate(str(r["date"]))],
              ["Due Date", zDate(str(r["due_date"]))],
              ["Delivery Date", zDate(str(r["delivery_date"]))],
              ["Reference#", str(r["reference_number"])],
              ["Purchase Order#", isReceive ? str(r["purchaseorder_number"]) : ""],
              ["Payment Terms", str(r["payment_terms_label"])],
              ["Payment Mode", str(r["payment_mode"])],
              ["Paid Through", str(r["paid_through_account_name"])],
              ["Shipment Method", str(r["shipment_method"])],
              ...customFields.map((c) => [c.label, str(c.value)] as [string, string]),
              [
                "Frequency",
                r["recurrence_frequency"]
                  ? frequency(Number(r["repeat_every"]) || null, str(r["recurrence_frequency"]))
                  : "",
              ],
              ["Start Date", zDate(str(r["start_date"]))],
              ["Next Date", zDate(str(r["next_date"]))],
              ["Expense Account", str(r["account_name"])],
            ]}
          />
          <div className="space-y-4 text-sm">
            {vendorAddress.length ? (
              <div>
                <p className="text-xs uppercase text-muted-foreground">Vendor Address</p>
                <p className={LINK}>{d.vendor?.name}</p>
                {vendorAddress.map((l) => (
                  <p key={l}>{l}</p>
                ))}
              </div>
            ) : null}
            {deliveryAddress.length && !isPayment ? (
              <div>
                <p className="text-xs uppercase text-muted-foreground">Delivery Address</p>
                {deliveryAddress.map((l) => (
                  <p key={l}>{l}</p>
                ))}
              </div>
            ) : null}
          </div>
        </div>

        {d.lines?.length ? <Lines def={def} lines={d.lines} sym={sym} /> : null}

        {isPayment && d.bills?.length ? (
          <div className="mt-6">
            <p className="mb-2 font-medium">Payment for</p>
            <table className="w-full text-sm">
              <thead className="bg-[#3c3c3c] text-left text-xs text-white">
                <tr>
                  <th className="px-3 py-2">Bill Number</th>
                  <th className="px-3 py-2">Bill Date</th>
                  <th className="px-3 py-2 text-right">Bill Amount</th>
                  <th className="px-3 py-2 text-right">Payment Amount</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-border">
                {d.bills.map((b) => (
                  <tr key={b.id}>
                    <td className="px-3 py-2">{b.number}</td>
                    <td className="px-3 py-2">{zDate(b.date)}</td>
                    <td className="px-3 py-2 text-right">{m(b.total)}</td>
                    <td className="px-3 py-2 text-right">{m(b.amount_applied)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        ) : null}

        {!isPayment && !isReceive ? (
          <div className="ml-auto mt-4 w-full max-w-xs space-y-1 text-sm">
            {(
              [
                ["Sub Total", r["sub_total"]],
                ["Tax", r["tax_total"]],
                ["Adjustment", r["adjustment"]],
                ["Total", r["total"] ?? r["amount"]],
                ["Balance Due", def.id === "bills" ? r["balance"] : null],
              ] as [string, unknown][]
            )
              .filter(([, v]) => v !== null && v !== undefined && v !== "")
              .map(([k, v]) => (
                <div
                  key={k}
                  className={`flex justify-between ${k === "Total" || k === "Balance Due" ? "border-t border-border pt-1 font-semibold" : ""}`}
                >
                  <span>{k}</span>
                  <span>{m(v)}</span>
                </div>
              ))}
          </div>
        ) : null}

        {withholding.length ? (
          <div className="ml-auto mt-3 w-full max-w-xs rounded-md bg-muted/40 px-3 py-2 text-sm">
            <p className="text-xs uppercase text-muted-foreground">Withholding tax</p>
            {withholding.map((t, i) => (
              <div key={i} className="flex justify-between">
                <span>
                  {t.name}
                  {t.percentage ? ` (${t.percentage}%)` : ""}
                </span>
                <span>{m(t.amount)}</span>
              </div>
            ))}
          </div>
        ) : null}

        {r["notes"] ? (
          <div className="mt-6 text-sm">
            <p className="text-xs uppercase text-muted-foreground">Notes</p>
            <p className="whitespace-pre-wrap">{str(r["notes"])}</p>
          </div>
        ) : null}
        {r["terms"] ? (
          <div className="mt-4 text-sm">
            <p className="text-xs uppercase text-muted-foreground">Terms &amp; Conditions</p>
            <p className="whitespace-pre-wrap">{str(r["terms"])}</p>
          </div>
        ) : null}
      </article>
    </>
  );
}

function Lines({ def, lines, sym }: { def: ModuleDef; lines: Rec[]; sym: string | null }) {
  const isPO = def.id === "purchase_orders";
  const isReceive = def.id === "purchase_receives";
  const qty = (l: Rec) =>
    `${l["quantity"] !== null && l["quantity"] !== undefined ? Number(l["quantity"]).toLocaleString("en-PH") : ""} ${str(l["unit"])}`;
  return (
    <div className="mt-6 overflow-x-auto">
      <table className="w-full text-sm">
        <thead className="bg-[#3c3c3c] text-left text-xs text-white">
          <tr>
            <th className="px-3 py-2">#</th>
            <th className="px-3 py-2">Item &amp; Description</th>
            {isPO || isReceive ? null : <th className="px-3 py-2">Account</th>}
            <th className="px-3 py-2 text-right">{isPO ? "Ordered" : "Qty"}</th>
            {isPO ? <th className="px-3 py-2">Warehouse Name</th> : null}
            {isPO || isReceive ? <th className="px-3 py-2">Status</th> : null}
            {isReceive ? null : <th className="px-3 py-2 text-right">Rate</th>}
            {isReceive ? null : <th className="px-3 py-2 text-right">Amount</th>}
          </tr>
        </thead>
        <tbody className="divide-y divide-border">
          {lines.map((l, i) => (
            <tr key={str(l["id"])} className="align-top">
              <td className="px-3 py-2">{i + 1}</td>
              <td className="px-3 py-2">
                <span className="font-medium">{str(l["name"])}</span>
                {l["sku"] ? (
                  <span className="block text-xs text-muted-foreground">SKU : {str(l["sku"])}</span>
                ) : null}
                {l["description"] ? (
                  <span className="block text-xs text-muted-foreground">
                    {str(l["description"])}
                  </span>
                ) : null}
              </td>
              {isPO || isReceive ? null : (
                <td className="px-3 py-2 text-xs">{str(l["account_name"])}</td>
              )}
              <td className="whitespace-nowrap px-3 py-2 text-right">{qty(l)}</td>
              {isPO ? <td className="px-3 py-2 text-xs">{str(l["warehouse_name"])}</td> : null}
              {isPO ? (
                <td className="px-3 py-2 text-xs">
                  <p>{Number(l["quantity_received"] ?? 0)} Received</p>
                  <p>{Number(l["quantity_billed"] ?? 0)} Billed</p>
                </td>
              ) : null}
              {isReceive ? (
                <td className="px-3 py-2 text-xs">{statusLabel(str(l["bill_status"])) || ""}</td>
              ) : null}
              {isReceive ? null : (
                <td className="px-3 py-2 text-right">{money(str(l["rate"]), sym)}</td>
              )}
              {isReceive ? null : (
                <td className="px-3 py-2 text-right">{money(str(l["item_total"]), sym)}</td>
              )}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function ExpenseBody({ d }: { d: Detail }) {
  const r = d.record;
  const tags = (Array.isArray(r["tags"]) ? r["tags"] : []) as { name: string; value: string }[];
  return (
    <article className="grid gap-6 rounded-md border border-border bg-white p-6 text-[#222] shadow-sm md:grid-cols-2">
      <div className="space-y-4 text-sm">
        <div>
          <p className="text-xs text-muted-foreground">Expense Amount</p>
          <p className="text-2xl text-red-500">
            {money(str(r["total"] ?? r["amount"]), str(r["currency_symbol"]) || null)}{" "}
            <span className="text-xs text-muted-foreground">on {zDate(str(r["date"]))}</span>
          </p>
          <p className="text-xs uppercase">{statusLabel(str(r["status"]))}</p>
        </div>
        {r["account_name"] ? (
          <span className="inline-block rounded bg-[#e3eefc] px-2 py-1 text-xs">
            {str(r["account_name"])}
          </span>
        ) : null}
        <KV
          rows={[
            ["Employee", str(r["employee"])],
            ["Vendor", d.vendor?.name ?? ""],
            ["Paid Through", str(r["paid_through_account_name"])],
            ["Ref #", str(r["reference_number"])],
            ["Customer", str(r["customer_name"])],
          ]}
        />
        {r["description"] ? <p>{str(r["description"])}</p> : null}
      </div>
      <div className="space-y-4 text-sm">
        {r["report_name"] || r["report_number"] ? (
          <div>
            <p className="font-medium">From Zoho Expense</p>
            <KV
              rows={[
                ["Report Name", str(r["report_name"])],
                ["Report#", str(r["report_number"])],
                ["Merchant", str(r["merchant"])],
              ]}
            />
          </div>
        ) : null}
        {tags.length ? (
          <div>
            <p className="mb-1 font-medium">Associated Tags</p>
            <div className="flex flex-wrap gap-2">
              {tags.map((t) => (
                <span key={t.name} className="rounded border border-border px-2 py-0.5 text-xs">
                  {t.name}: {t.value}
                </span>
              ))}
            </div>
          </div>
        ) : null}
        <p className="text-xs text-muted-foreground">
          Receipts and attachments: open the expense in Zoho.
        </p>
      </div>
    </article>
  );
}

function VendorBody({ d }: { d: Detail }) {
  const r = d.record;
  const [tab, setTab] = useState<"overview" | "transactions">("overview");
  const tx = useQuery({
    queryKey: ["purchases", "transactions", str(r["id"])],
    queryFn: () =>
      load<Transactions>({ view: "transactions", module: "vendors", id: str(r["id"]) }),
    enabled: tab === "transactions",
  });
  const primary = (d.contacts ?? []).find((c) => c["is_primary_contact"]) ?? d.contacts?.[0];
  const billing = (Array.isArray(r["billing_address"]) ? r["billing_address"] : []) as string[];
  const shipping = (Array.isArray(r["shipping_address"]) ? r["shipping_address"] : []) as string[];
  return (
    <>
      <div className="flex gap-5 border-b border-border text-sm">
        {(["overview", "transactions"] as const).map((t) => (
          <button
            key={t}
            type="button"
            onClick={() => setTab(t)}
            className={`-mb-px border-b-2 pb-2 capitalize ${tab === t ? "border-[#2b6cd5] font-medium" : "border-transparent text-muted-foreground"}`}
          >
            {t}
          </button>
        ))}
      </div>
      {tab === "overview" ? (
        <div className="grid gap-5 md:grid-cols-[300px_minmax(0,1fr)]">
          <div className="space-y-4 rounded-md bg-card p-4 text-sm">
            {primary ? (
              <div className="rounded-md bg-muted/40 p-3">
                <p className="font-medium">
                  {[primary["first_name"], primary["last_name"]].map(str).filter(Boolean).join(" ")}
                </p>
                <p className="text-xs">{str(primary["email"])}</p>
                <p className="text-xs">{str(primary["phone"]) || str(primary["mobile"])}</p>
              </div>
            ) : null}
            <div>
              <p className="mb-1 text-xs font-semibold uppercase text-muted-foreground">Address</p>
              <p className="text-xs text-muted-foreground">Billing Address</p>
              {billing.length ? billing.map((l) => <p key={l}>{l}</p>) : <p>No Billing Address</p>}
              <p className="mt-2 text-xs text-muted-foreground">Shipping Address</p>
              {shipping.length ? (
                shipping.map((l) => <p key={l}>{l}</p>)
              ) : (
                <p>No Shipping Address</p>
              )}
            </div>
            <div>
              <p className="mb-1 text-xs font-semibold uppercase text-muted-foreground">
                Other Details
              </p>
              <KV
                rows={[
                  ["Vendor Number", str(r["vendor_number"])],
                  ["Default Currency", str(r["currency_code"])],
                  ["Payment Terms", str(r["payment_terms_label"])],
                  ["Source", str(r["source"])],
                  ["TIN", str(r["tax_reg_no"])],
                  ["Business Style", str(r["business_style"])],
                  ["Status", statusLabel(str(r["status"]))],
                ]}
              />
            </div>
            {d.contacts?.length ? (
              <div>
                <p className="mb-1 text-xs font-semibold uppercase text-muted-foreground">
                  Contact Persons
                </p>
                {d.contacts.map((c) => (
                  <p key={str(c["id"])}>
                    {[c["first_name"], c["last_name"]].map(str).filter(Boolean).join(" ")}{" "}
                    <span className="text-xs text-muted-foreground">{str(c["email"])}</span>
                  </p>
                ))}
              </div>
            ) : null}
            {d.bank_accounts?.length ? (
              <div>
                <p className="mb-1 text-xs font-semibold uppercase text-muted-foreground">
                  Bank Details
                </p>
                {d.bank_accounts.map((b) => (
                  <p key={str(b["id"])}>
                    {str(b["bank_name"])} ••••{str(b["account_number_last4"])}
                  </p>
                ))}
              </div>
            ) : null}
          </div>
          <div className="space-y-4 text-sm">
            <div>
              <p className="text-xs text-muted-foreground">Payment due period</p>
              <p>{str(r["payment_terms_label"]) || "—"}</p>
            </div>
            <div>
              <p className="mb-2 text-base font-medium">Payables</p>
              <table className="w-full text-sm">
                <thead className="bg-muted/40 text-left text-xs uppercase text-muted-foreground">
                  <tr>
                    <th className="px-3 py-2">Currency</th>
                    <th className="px-3 py-2 text-right">Outstanding Payables</th>
                    <th className="px-3 py-2 text-right">Unused Credits</th>
                  </tr>
                </thead>
                <tbody>
                  <tr>
                    <td className="px-3 py-2">{str(r["currency_code"]) || "PHP"}</td>
                    <td className="px-3 py-2 text-right">
                      {money(str(r["outstanding_payable_amount"])) || "PHP0.00"}
                    </td>
                    <td className="px-3 py-2 text-right">
                      {money(str(r["unused_credits_payable_amount"])) || "PHP0.00"}
                    </td>
                  </tr>
                </tbody>
              </table>
            </div>
          </div>
        </div>
      ) : (
        <div className="space-y-4">
          {tx.isLoading ? <SkeletonRows rows={4} /> : null}
          {Object.entries(tx.data?.modules ?? {}).map(([m, v]) => (
            <div key={m} className="rounded-md border border-border bg-card">
              <p className="border-b border-border px-4 py-2 text-sm font-medium">
                {moduleDef(m)?.label ?? m}{" "}
                <span className="text-muted-foreground">({v.count})</span>
              </p>
              {v.recent.length ? (
                <table className="w-full text-sm">
                  <thead className="text-left text-xs uppercase text-muted-foreground">
                    <tr>
                      <th className="px-4 py-1.5">Date</th>
                      <th className="px-4 py-1.5">Number</th>
                      <th className="px-4 py-1.5 text-right">Amount</th>
                      <th className="px-4 py-1.5">Status</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-border">
                    {v.recent.map((x) => (
                      <tr key={x.id}>
                        <td className="px-4 py-1.5">{zDate(x.date)}</td>
                        <td className={`px-4 py-1.5 ${LINK}`}>{x.number}</td>
                        <td className="px-4 py-1.5 text-right">{money(x.total)}</td>
                        <td className="px-4 py-1.5">
                          {x.status ? <StatusText s={x.status} /> : null}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              ) : (
                <p className="px-4 py-2 text-xs text-muted-foreground">No records.</p>
              )}
            </div>
          ))}
        </div>
      )}
    </>
  );
}
