import { useEffect, useRef, useState, type ReactNode } from "react";
import { createFileRoute, Link, notFound } from "@tanstack/react-router";
import { keepPreviousData, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  ArrowLeftRight,
  ChevronDown,
  ChevronRight,
  FileText,
  History as HistoryIcon,
  MoreHorizontal,
  Paperclip,
  Pencil,
  Plus,
  Search,
  Sparkles,
  X,
} from "lucide-react";
import { AppShell } from "@/components/AppShell";
import { BillDocument } from "@/components/purchases/BillDocument";
import { BillForm, type SavedBill } from "@/components/purchases/BillForm";
import {
  ColumnsMenu,
  MoreMenu,
  Pager,
  PayablesBar,
  ViewPicker,
  type BillsSummary,
} from "@/components/purchases/zoho-list";
import { useStored, ZOHO_FONT } from "@/lib/purchases-ui";
import { billSaver } from "@/lib/auth";
import { useMe } from "@/lib/use-me";
import { SkeletonRows } from "@/components/collections/Skeleton";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";
import { Popover, PopoverContent, PopoverTrigger } from "@/components/ui/popover";
import { Sheet, SheetContent, SheetDescription, SheetTitle } from "@/components/ui/sheet";
import {
  frequency,
  listCsv,
  moduleDef,
  money,
  scheduleNotice,
  sortChoices,
  statusLabel,
  statusText,
  statusTone,
  viewLabel,
  zDate,
  zohoLink,
  zohoNewLink,
  hubEvent,
  type Col,
  type ModuleDef,
  type HistoryEvent,
  type HubEvent,
  type ScheduleAttention,
} from "@/lib/purchases-modules";

// Purchases, laid out like Rare Global Food's own Zoho Books Purchases (Prince, 21 Dec: "I want same"): Zoho's left
// submenu, "All Bills ▾" views, Zoho's list columns, the bills summary bar, the split view with the record on the right.
// Records are created and changed in Zoho ("+ New" and "Open in Zoho" go there), except draft bills: the admin
// login, or an employee's own, gets New Bill and Edit here (Prince, 23 Dec). Data: rgf-purchases' copy.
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
  // ?open=123 is the record on the right, so a related record, a shared link and the back button all work.
  // ?new=1 and ?edit=123 are the bill form.
  validateSearch: (search: Record<string, unknown>): { open?: number; edit?: number; new?: 1 } => {
    const id = (k: string) => {
      const n = Number(search[k]);
      return Number.isInteger(n) && n > 0 ? n : null;
    };
    const [open, edit] = [id("open"), id("edit")];
    if (edit) return { edit };
    if (id("new")) return { new: 1 };
    return open ? { open } : {};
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
  /** null: named on the Zoho record, not copied to the Finance Hub yet. */
  id: number | null;
  reference_number?: string | null;
  payment_mode?: string | null;
  number: string | null;
  date: string | null;
  status: string | null;
  total: string | null;
  amount_applied?: string | null;
}
interface Detail {
  record: Rec;
  vendor?: { id: number | null; name: string; email: string | null } | null;
  lines?: Rec[];
  bills?: Ref[];
  purchase_orders?: Ref[];
  receives?: Ref[];
  payments?: Ref[];
  credits?: Ref[];
  contacts?: Rec[];
  addresses?: Rec[];
  bank_accounts?: Rec[];
  /** Bills: null for a draft that can be edited in the Finance Hub, otherwise why not. */
  edit_reason?: string | null;
  hub_history?: HubEvent[];
  synced_at?: string | null;
}
interface Transactions {
  modules: Record<string, { count: number; recent: Ref[] }>;
  open_bills_balance: string;
}
async function load<T>(params: Record<string, string>): Promise<T> {
  const r = await fetch(`/api/purchases?${new URLSearchParams(params)}`);
  const body = (await r.json().catch(() => ({}))) as T & { error?: string };
  if (!r.ok) throw new Error(body.error || "Purchases could not be read");
  return body;
}

const str = (v: unknown): string => (v === null || v === undefined ? "" : String(v));
const LINK = "text-[#1c5bd9] hover:underline";

function PurchasesPage() {
  const { module } = Route.useParams();
  const def = moduleDef(module)!;
  // The submenu (Vendors, Expenses, ...) is in the side menu under Purchases, as in Zoho Books.
  return <ModuleView key={def.id} def={def} />;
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
      className={`shrink-0 border-b px-4 py-2 text-center text-[13px] print:hidden ${notice.tone === "danger" ? "border-destructive/30 bg-destructive/10 text-destructive" : "border-warning/40 bg-warning-soft text-warning-strong"}`}
    >
      {notice.text}
    </div>
  );
}

/** May this person create and edit draft bills here? Saving is turned on, and this login may save. */
function useBillSaving(on: boolean): boolean {
  const me = useMe();
  const allowed = billSaver(me.data) !== null;
  const saving = useQuery({
    queryKey: ["purchases", "bill-saving"],
    queryFn: () => load<{ enabled?: boolean }>({ view: "bill-saving" }),
    enabled: on && allowed,
    staleTime: 60_000,
    retry: false,
  });
  return on && allowed && saving.data?.enabled === true;
}

const EXPORT_MAX = 10_000;

/** All rows of the list as it is filtered and sorted now, from the Finance Hub's copy (no Zoho calls). */
async function allRows(filters: Record<string, string>): Promise<Rec[]> {
  const rows: Rec[] = [];
  for (let page = 1; rows.length < EXPORT_MAX; page++) {
    const got =
      (await load<ListAnswer>({ ...filters, page: String(page), per_page: "200" })).items ?? [];
    rows.push(...got);
    if (got.length < 200) break;
  }
  return rows.slice(0, EXPORT_MAX);
}

function saveCsv(def: ModuleDef, rows: Rec[]) {
  const a = document.createElement("a");
  a.href = URL.createObjectURL(new Blob([listCsv(def, rows)], { type: "text/csv;charset=utf-8" }));
  a.download = `${def.label} ${new Date().toISOString().slice(0, 10)}.csv`;
  a.click();
  URL.revokeObjectURL(a.href);
}

function ModuleView({ def }: { def: ModuleDef }) {
  const navigate = Route.useNavigate();
  const at = Route.useSearch();
  const openId = at.open ?? null;
  const canSave = useBillSaving(def.id === "bills");
  const queries = useQueryClient();
  const [justSaved, setJustSaved] = useState<SavedBill | null>(null);
  const open = (id: number | null) => navigate({ search: id === null ? {} : { open: id } });
  const [status, setStatus] = useState("");
  const [q, setQ] = useState("");
  const [search, setSearch] = useState("");
  const [sort, setSort] = useState(def.defaultSort ?? "");
  const [page, setPage] = useState(1);
  const [size, setSize] = useState(25); // Zoho's default page size
  const [picked, setPicked] = useState<Map<number, Rec>>(new Map());
  const [hidden, setHidden] = useStored<string[]>(`finance-hub:columns:${def.id}`, []);
  const [clip, setClip] = useStored("finance-hub:purchases-clip", false);
  const [exporting, setExporting] = useState(false);
  const [exportError, setExportError] = useState<string | null>(null);
  const searchRef = useRef<HTMLInputElement>(null);

  // Zoho's shortcuts: "/" goes to the search, Esc clears the ticked rows.
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      const typing = /^(INPUT|TEXTAREA|SELECT)$/.test((e.target as HTMLElement).tagName);
      if (e.key === "/" && !typing) {
        e.preventDefault();
        searchRef.current?.focus();
      }
      if (e.key === "Escape" && !typing) setPicked(new Map());
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, []);

  const filters: Record<string, string> = { view: "list", module: def.id };
  if (status) filters["status"] = status;
  if (search) filters["q"] = search;
  if (sort) filters["sort"] = sort;
  const params = { ...filters, page: String(page), per_page: String(size) };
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
  const present = new Set((list.data?.statuses ?? []).map((s) => s.status ?? ""));
  // Bills always lists all of Zoho's views; the other modules those that have records, plus any new status.
  const views = [
    ...def.views.filter((v) => def.id === "bills" || present.has(v)),
    ...[...present].filter((v) => v && !def.views.includes(v)),
  ];
  const cols = def.cols.filter((c) => !hidden.includes(c.key));

  const reset = (fn: () => void) => {
    fn();
    setPage(1);
    setPicked(new Map());
  };
  const toggle = (r: Rec) =>
    setPicked((m) => {
      const next = new Map(m);
      const id = Number(r["id"]);
      if (!next.delete(id)) next.set(id, r);
      return next;
    });
  const allPicked = items.length > 0 && items.every((r) => picked.has(Number(r["id"])));
  const toggleAll = () =>
    setPicked(allPicked ? new Map() : new Map(items.map((r) => [Number(r["id"]), r])));

  const exportAll = async () => {
    setExporting(true);
    setExportError(null);
    try {
      saveCsv(def, await allRows(filters));
    } catch (e) {
      setExportError(e instanceof Error ? e.message : "Export failed");
    } finally {
      setExporting(false);
    }
  };

  const topBar = (
    <form
      className="flex h-9 w-full max-w-[300px] items-center gap-2 rounded-md border border-[#5a5f78] bg-[#353a51] px-2.5 text-white focus-within:border-[#408dfb]"
      onSubmit={(e) => {
        e.preventDefault();
        reset(() => setSearch(q.trim()));
        if (openId !== null) void open(null);
      }}
    >
      <Search className="h-4 w-4 shrink-0" />
      <input
        ref={searchRef}
        value={q}
        onChange={(e) => setQ(e.target.value)}
        placeholder={`Search in ${def.label} ( / )`}
        maxLength={80}
        aria-label={`Search in ${def.label}`}
        className="w-full bg-transparent text-[13px] outline-none placeholder:text-[#c3c6d6] placeholder:opacity-100"
      />
      {q || search ? (
        <button
          type="button"
          aria-label="Clear search"
          onClick={() => {
            setQ("");
            reset(() => setSearch(""));
          }}
        >
          <X className="h-3.5 w-3.5" />
        </button>
      ) : null}
    </form>
  );

  const picker = (small: boolean) => (
    <ViewPicker
      small={small}
      title={status ? viewLabel(def, status) : def.allLabel}
      value={status}
      views={[{ id: "", label: "All" }, ...views.map((v) => ({ id: v, label: statusLabel(v) }))]}
      onPick={(v) => reset(() => setStatus(v))}
    />
  );
  const newButton = (small: boolean) => {
    const look = `flex h-8 items-center gap-1 rounded bg-[#408dfb] text-[13px] text-white hover:bg-[#2f7ae5] ${small ? "px-2" : "px-3"}`;
    const inside = (
      <>
        <Plus className="h-4 w-4" />
        {small ? null : "New"}
      </>
    );
    return canSave ? (
      <button
        type="button"
        aria-label="New Bill"
        className={look}
        onClick={() => void navigate({ search: { new: 1 } })}
      >
        {inside}
      </button>
    ) : (
      <a
        href={zohoNewLink(def)}
        target="_blank"
        rel="noreferrer"
        aria-label="New (opens Zoho Books)"
        title="New records are created in Zoho Books"
        className={look}
      >
        {inside}
      </a>
    );
  };
  const actions = (small: boolean) => (
    <div className="flex shrink-0 items-center gap-2.5">
      {newButton(small)}
      <MoreMenu
        sorts={sortChoices(def)}
        sort={sort}
        onSort={(v) => reset(() => setSort(v))}
        onExport={() => void exportAll()}
        exporting={exporting}
        onRefresh={() => {
          void list.refetch();
          if (def.id === "bills") void summary.refetch();
        }}
      />
    </div>
  );
  const problem = exportError ?? list.error?.message ?? null;
  const alert = problem ? (
    <p role="alert" className="shrink-0 bg-[#fdeaec] px-5 py-2 text-[13px] text-[#c0392b]">
      {problem}
    </p>
  ) : null;
  const pager = (compact: boolean) => (
    <Pager
      page={page}
      size={size}
      total={total}
      compact={compact}
      onPage={setPage}
      onSize={(n) => reset(() => setSize(n))}
    />
  );
  const empty = (
    <p className="p-10 text-center text-[13px] text-[#6c718a]">
      {search || status
        ? "There are no records matching this view or search."
        : "Nothing here yet. Records appear once they are imported from Zoho Books or change there."}
    </p>
  );

  let content: ReactNode;
  if (list.data?.configured === false)
    content = (
      <section className="p-6">
        <h2 className="text-base font-bold">Purchases is not connected yet</h2>
        <p className="mt-2 max-w-2xl text-sm text-muted-foreground">
          The Finance Hub needs PURCHASES_URL and PURCHASES_API_KEY (the same key as
          rgf-purchases&apos; SERVICE_API_KEY).
        </p>
      </section>
    );
  else if (def.id === "bills" && (at.new || at.edit))
    content = (
      <BillForm
        key={at.edit ?? "new"}
        id={at.edit ?? null}
        onClose={() => void open(at.edit ?? null)}
        onSaved={(b) => {
          setJustSaved(b);
          void queries.invalidateQueries({ queryKey: ["purchases"] });
          void open(b.id);
        }}
      />
    );
  else if (openId !== null)
    content = (
      <div className="flex min-h-0 flex-1">
        <aside className="hidden w-[360px] shrink-0 flex-col border-r border-[#ebeaf2] md:flex lg:w-[320px] xl:w-[360px] print:hidden">
          <div className="flex h-[65px] shrink-0 items-center justify-between gap-2 border-b border-[#ebeaf2] pl-1.5 pr-3.5">
            {picker(true)}
            {actions(true)}
          </div>
          {alert}
          <div className="min-h-0 flex-1 overflow-y-auto">
            {list.isLoading ? <SkeletonRows rows={8} /> : null}
            <ul>
              {items.map((r) => (
                <NarrowItem
                  key={str(r["id"])}
                  def={def}
                  r={r}
                  active={openId === Number(r["id"])}
                  picked={picked.has(Number(r["id"]))}
                  onPick={() => toggle(r)}
                  onOpen={() => void open(Number(r["id"]))}
                />
              ))}
            </ul>
            {!list.isLoading && !list.error && items.length === 0 ? empty : null}
            {pager(true)}
          </div>
        </aside>
        <RecordPane
          key={openId}
          def={def}
          id={openId}
          onClose={() => void open(null)}
          onEdit={canSave ? () => void navigate({ search: { edit: openId } }) : null}
          saved={justSaved?.id === openId ? justSaved : null}
          onSeen={() => setJustSaved(null)}
        />
      </div>
    );
  else
    content = (
      <>
        {picked.size ? (
          <div className="mx-2.5 my-1.5 flex h-[52px] shrink-0 items-center gap-3 rounded-lg bg-white px-2.5 text-[13px] shadow-[0_3px_12px_rgba(33,38,60,0.18)]">
            <button
              type="button"
              onClick={() => saveCsv(def, [...picked.values()])}
              className="h-8 rounded border border-[#d7d5e2] bg-[#f5f5f5] px-2.5 hover:bg-[#ebebeb]"
            >
              Export Selected
            </button>
            <span className="mx-1 h-3 border-l border-[#d7d5e2]" />
            <span className="flex h-7 min-w-7 items-center justify-center rounded-full bg-[#e6f0ff] px-1.5 font-medium">
              {picked.size}
            </span>
            Selected
            <button
              type="button"
              onClick={() => setPicked(new Map())}
              className="ml-auto flex items-center gap-1 text-[#6c718a]"
              aria-label="Clear selection"
            >
              Esc <X className="h-4 w-4 text-[#e54643]" />
            </button>
          </div>
        ) : (
          <div className="flex h-[65px] shrink-0 items-center justify-between gap-3 border-b border-[#ebeaf2] pl-3.5 pr-4">
            {picker(false)}
            {actions(false)}
          </div>
        )}
        {alert}
        <div className="min-h-0 flex-1 overflow-auto lg:flex lg:flex-col lg:overflow-hidden">
          {def.id === "bills" && summary.data && !picked.size ? (
            <PayablesBar s={summary.data} />
          ) : null}
          <div className="min-h-0 overflow-x-auto lg:flex-1 lg:overflow-auto">
            <table className="w-full border-separate border-spacing-0 text-[13px] leading-[20.8px] text-black">
              <thead className="sticky top-0 z-[1]">
                <tr className="bg-[#f9f9fb] text-left text-[11px] font-semibold uppercase leading-[17.6px] text-[#6c718a]">
                  <th className="w-[60px] min-w-[60px] py-2.5 pl-3.5 pr-1.5">
                    <span className="flex items-center gap-2.5">
                      <ColumnsMenu
                        def={def}
                        hidden={hidden}
                        onHidden={setHidden}
                        clip={clip}
                        onClip={setClip}
                      />
                      <Tick label="Select all" on={allPicked} onChange={toggleAll} />
                    </span>
                  </th>
                  {cols.map((c) => (
                    <th
                      key={c.key}
                      className={`whitespace-nowrap px-2 py-2.5 font-semibold ${isRight(c) ? "text-right" : ""} ${c.kind === "dot" ? "text-center" : ""}`}
                    >
                      {c.sortable ? (
                        <button
                          type="button"
                          onClick={() =>
                            reset(() => setSort((s) => (s === c.key ? `-${c.key}` : c.key)))
                          }
                          className="uppercase hover:text-[#21263c]"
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
              <tbody>
                {items.map((r) => {
                  const on = picked.has(Number(r["id"]));
                  return (
                    <tr
                      key={str(r["id"])}
                      onClick={() => void open(Number(r["id"]))}
                      className={`cursor-pointer hover:bg-[#f6f6fb] ${on ? "bg-[#f0f0fb]" : ""}`}
                    >
                      <td
                        className="border-b border-[#ebeaf2] py-3 pl-[38px] pr-1.5 align-top"
                        onClick={(e) => e.stopPropagation()}
                      >
                        <Tick
                          label={`Select ${str(r[def.titleKey])}`}
                          on={on}
                          onChange={() => toggle(r)}
                        />
                      </td>
                      {cols.map((c) => (
                        <td
                          key={c.key}
                          className={`border-b border-[#ebeaf2] px-2 py-3 align-top ${clip ? "max-w-[190px] truncate" : cellWidth(c)} ${isRight(c) ? "text-right" : ""}`}
                        >
                          {c.kind === "link" ? (
                            <button
                              type="button"
                              className="text-left"
                              onClick={(e) => {
                                e.stopPropagation();
                                void open(Number(r["id"]));
                              }}
                            >
                              <Cell col={c} row={r} />
                            </button>
                          ) : (
                            <Cell col={c} row={r} />
                          )}
                        </td>
                      ))}
                    </tr>
                  );
                })}
              </tbody>
            </table>
            {list.isLoading ? <SkeletonRows rows={8} /> : null}
            {!list.isLoading && !list.error && items.length === 0 ? empty : null}
            {pager(false)}
          </div>
        </div>
      </>
    );

  return (
    <AppShell title={def.label} fill topBar={topBar}>
      <ScheduleBanner />
      <div className="flex min-h-0 flex-1 flex-col bg-white" style={ZOHO_FONT}>
        {content}
      </div>
    </AppShell>
  );
}

function Tick({ label, on, onChange }: { label: string; on: boolean; onChange: () => void }) {
  return (
    <input
      type="checkbox"
      aria-label={label}
      checked={on}
      onChange={onChange}
      className="mt-[3px] h-3.5 w-3.5 shrink-0 cursor-pointer rounded accent-[#408dfb]"
    />
  );
}

const isRight = (c: Col) => c.kind === "money" || c.kind === "number";

/** Zoho's columns are 150 px and wrap; the table scrolls sideways when they do not fit. */
function cellWidth(c: Col): string {
  if (isRight(c)) return "min-w-[150px] whitespace-nowrap";
  if (c.kind === "date" || c.kind === "status") return "min-w-[150px]";
  if (c.kind === "dot") return "text-center";
  return "min-w-[150px] max-w-[260px] break-words";
}

// Zoho's own status colours, read from its Bills list.
const TONE = {
  info: "text-[#408dfb]",
  ok: "text-[#22b378]",
  warn: "text-[#eb6100]",
  bad: "text-[#f76831]",
  muted: "text-[#879697]",
} as const;

function StatusText({ s, overdue }: { s: string; overdue?: number | null }) {
  if (!s && !overdue) return null;
  return (
    <span className={`text-xs uppercase ${TONE[statusTone(s, overdue)]}`}>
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
      return <span className={`font-medium ${LINK}`}>{str(v) || "—"}</span>;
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
  picked,
  onPick,
  onOpen,
}: {
  def: ModuleDef;
  r: Rec;
  active: boolean;
  picked: boolean;
  onPick: () => void;
  onOpen: () => void;
}) {
  const name =
    def.id === "vendors" ? str(r["contact_name"]) : str(r["vendor_name"]) || str(r[def.titleKey]);
  const amount = def.amountKey ? r[def.amountKey] : null;
  const line = (def.listLine ?? [])
    .map((k) => ({ k, text: k.endsWith("date") ? zDate(str(r[k])) : str(r[k]) }))
    .filter((x) => x.text);
  return (
    <li
      className={`flex gap-2.5 border-b border-[#ebeaf2] pl-4 pr-6 ${active ? "bg-[#f0f0fb]" : "hover:bg-[#f6f6fb]"}`}
    >
      <span className="pt-3">
        <Tick label={`Select ${str(r[def.titleKey])}`} on={picked} onChange={onPick} />
      </span>
      <button
        type="button"
        onClick={onOpen}
        aria-current={active}
        className="min-w-0 flex-1 py-2.5 text-left"
      >
        <span className="flex justify-between gap-3 text-sm font-medium text-[#21263c]">
          <span className="truncate">{name || "—"}</span>
          <span className="whitespace-nowrap">
            {def.id === "purchase_receives"
              ? str(amount)
              : money(str(amount), str(r["currency_symbol"]) || null)}
          </span>
        </span>
        {line.length ? (
          <span className="mt-1 flex flex-wrap items-center gap-x-2 text-[13px] text-[#4c526c]">
            {line.map((x, i) => (
              <span key={x.k} className="flex items-center gap-1">
                {i ? <span className="mr-1 text-[#a5a9bd]">•</span> : null}
                {x.k === "transaction_posting_date" ? (
                  <ArrowLeftRight
                    className="h-3.5 w-3.5 rounded-full border border-[#4c526c] p-[1.5px]"
                    aria-label="Transaction Posting Date"
                  />
                ) : null}
                {x.text}
              </span>
            ))}
          </span>
        ) : null}
        <span className="mt-1.5 flex min-h-[18px] items-center justify-between text-[13px]">
          <StatusText
            s={str(r["status"])}
            overdue={typeof r["overdue_days"] === "number" ? r["overdue_days"] : null}
          />
          {r["has_attachment"] ? (
            <Paperclip className="h-4 w-4 text-[#6c718a]" aria-label="Has attachments" />
          ) : null}
        </span>
      </button>
    </li>
  );
}

const TOOL =
  "flex items-center gap-1.5 border-r border-[#dddce8] px-3.5 text-[13px] text-[#222536] hover:bg-[#ebeaf5]";
const HEAD_BTN =
  "flex h-8 items-center gap-1 rounded border border-[#d7d5e2] bg-[#f5f5f5] px-2 text-xs hover:bg-[#ebebeb]";

function RecordPane({
  def,
  id,
  onClose,
  onEdit,
  saved,
  onSeen,
}: {
  def: ModuleDef;
  id: number;
  onClose: () => void;
  /** null: this person cannot edit here. Only drafts get the button. */
  onEdit: (() => void) | null;
  /** Just saved from the form: say so, and name what Zoho did not keep. */
  saved: SavedBill | null;
  onSeen: () => void;
}) {
  const [drawer, setDrawer] = useState<"history" | "approval" | null>(null);
  const detail = useQuery({
    queryKey: ["purchases", "record", def.id, id],
    queryFn: () => load<Detail>({ view: "record", module: def.id, id: String(id) }),
  });
  const d = detail.data;
  const r = d?.record ?? {};
  const link = zohoLink(def, str(r["zoho_id"]));
  const files = (Array.isArray(r["attachments"]) ? r["attachments"] : []) as Attachment[];
  const zohoEvents = (Array.isArray(r["history"]) ? r["history"] : []) as HistoryEvent[];
  const events = withHubHistory(zohoEvents, d?.hub_history ?? []);
  const title =
    def.id === "expenses"
      ? "Expense Details"
      : str(r[def.titleKey]) || (detail.isLoading ? "…" : "—");
  return (
    <section className="flex min-w-0 flex-1 flex-col">
      <header className="flex h-[65px] shrink-0 items-center justify-between gap-3 px-5 print:hidden">
        <div className="min-w-0">
          {r["branch_name"] ? (
            <p className="text-[11px] text-[#4c526c]">Branch: {str(r["branch_name"])}</p>
          ) : null}
          <h2 className="truncate text-lg font-semibold leading-6 text-black">{title}</h2>
        </div>
        <div className="flex shrink-0 items-center gap-2.5">
          {d ? (
            <>
              <Popover>
                <PopoverTrigger className={HEAD_BTN} aria-label="Attachments" title="Attachments">
                  <Paperclip className="h-4 w-4" />
                  {files.length || null}
                </PopoverTrigger>
                <PopoverContent align="end" className="w-[310px] bg-white p-0" style={ZOHO_FONT}>
                  <p className="border-b border-[#ebeaf2] bg-[#f9f9fb] px-3 py-2.5 text-[13px] font-semibold">
                    Attachments
                  </p>
                  <AttachmentList files={files} link={link} />
                </PopoverContent>
              </Popover>
              <button
                type="button"
                className={HEAD_BTN}
                aria-label="History"
                title="History"
                onClick={() => setDrawer("history")}
              >
                <HistoryIcon className="h-4 w-4" />
              </button>
              <span className="h-4 border-l border-[#d7d5e2]" />
            </>
          ) : null}
          <button type="button" onClick={onClose} aria-label="Close">
            <X className="h-5 w-5 text-[#e54643]" />
          </button>
        </div>
      </header>
      {d ? (
        <div className="flex h-10 shrink-0 border-y border-[#dddce8] bg-[#f7f7fe] print:hidden">
          {onEdit && d.edit_reason === null ? (
            <button type="button" className={TOOL} onClick={onEdit}>
              <Pencil className="h-3.5 w-3.5" /> Edit
            </button>
          ) : null}
          <button type="button" className={TOOL} onClick={() => window.print()}>
            <FileText className="h-4 w-4" /> PDF/Print
          </button>
          {link || d.vendor?.id ? (
            <DropdownMenu>
              <DropdownMenuTrigger className={TOOL} aria-label="More actions">
                <MoreHorizontal className="h-4 w-4" />
              </DropdownMenuTrigger>
              <DropdownMenuContent align="start" className="bg-white p-1" style={ZOHO_FONT}>
                {d.vendor?.id ? (
                  <DropdownMenuItem asChild className="cursor-pointer text-[13px]">
                    <Link
                      to="/purchases/$module"
                      params={{ module: "vendors" }}
                      search={{ open: d.vendor.id }}
                    >
                      View Vendor
                    </Link>
                  </DropdownMenuItem>
                ) : null}
                {link ? (
                  <DropdownMenuItem asChild className="cursor-pointer text-[13px]">
                    <a href={link} target="_blank" rel="noreferrer">
                      Open in Zoho Books
                    </a>
                  </DropdownMenuItem>
                ) : null}
              </DropdownMenuContent>
            </DropdownMenu>
          ) : null}
        </div>
      ) : null}
      {saved ? (
        <div
          role="status"
          className={`flex shrink-0 items-start justify-between gap-3 px-5 py-2.5 text-[13px] print:hidden ${saved.not_kept.length ? "bg-[#fff4e5]" : "bg-[#e8f7ef]"}`}
        >
          <span>
            Bill {saved.bill_number} was saved in Zoho Books as a draft.
            {saved.not_kept.length
              ? ` Please check in Zoho Books, not saved as typed: ${saved.not_kept.join(", ")}.`
              : ""}
          </span>
          <button type="button" aria-label="Dismiss" onClick={onSeen}>
            <X className="h-4 w-4" />
          </button>
        </div>
      ) : null}
      <div className="pur-print min-h-0 flex-1 overflow-y-auto p-5">
        <style>{PRINT_CSS}</style>
        {detail.isLoading ? <SkeletonRows rows={6} /> : null}
        {detail.error ? (
          <p role="alert" className="text-sm text-destructive">
            {detail.error.message}
          </p>
        ) : null}
        {d ? (
          <>
            <div className="space-y-5 pb-8 print:hidden">
              <ApprovalLine r={r} onDetails={() => setDrawer("approval")} />
              {def.id === "bills" ? <WhatsNext status={str(r["status"])} link={link} /> : null}
              {def.id === "vendors" ? null : <Related def={def} d={d} />}
            </div>
            {def.id === "vendors" ? (
              <VendorBody d={d} />
            ) : def.id === "expenses" ? (
              <ExpenseBody d={d} />
            ) : def.id === "bills" ? (
              <BillDocument record={r} vendor={d.vendor} lines={d.lines ?? []} />
            ) : (
              <DocumentBody def={def} d={d} />
            )}
            <p className="mt-10 text-[11px] text-[#6c718a] print:hidden">
              Copy of Zoho Books{d.synced_at ? `, synced ${zDate(d.synced_at)}` : ""}. Changes are
              made in Zoho.
              {r["deleted_in_zoho"] ? " This record was deleted in Zoho." : ""}
            </p>
          </>
        ) : null}
      </div>
      <Sheet open={drawer !== null} onOpenChange={(o) => (o ? undefined : setDrawer(null))}>
        <SheetContent
          className="w-[380px] overflow-y-auto bg-white p-5 sm:max-w-[400px]"
          style={ZOHO_FONT}
        >
          <SheetTitle className="text-base font-medium" style={ZOHO_FONT}>
            {drawer === "approval" ? "Approval Details" : "History"}
          </SheetTitle>
          <SheetDescription className="sr-only">From the Zoho Books record</SheetDescription>
          <Timeline
            events={
              drawer === "approval"
                ? events.filter((e) => /^(Submitted|Approved|Rejected)/.test(e.what))
                : [...events].reverse()
            }
          />
        </SheetContent>
      </Sheet>
    </section>
  );
}

function AttachmentList({ files, link }: { files: Attachment[]; link: string | null }) {
  if (!files.length) return <p className="px-3 py-5 text-center text-[13px]">No Files Attached</p>;
  return (
    <div className="p-3 text-[13px]">
      <ul className="max-h-[260px] space-y-2 overflow-y-auto">
        {files.map((f, i) => (
          <li key={`${f.file_name}-${i}`} className="rounded bg-[#f9f9fb] px-2.5 py-2">
            <span className="block break-words">{f.file_name}</span>
            <span className="text-[11px] text-[#6c718a]">
              {[f.size ? `File Size: ${f.size}` : "", f.uploaded_on].filter(Boolean).join(" · ")}
            </span>
          </li>
        ))}
      </ul>
      {link ? (
        <a href={link} target="_blank" rel="noreferrer" className={`mt-2.5 block ${LINK}`}>
          Open the files in Zoho Books
        </a>
      ) : null}
    </div>
  );
}

function Timeline({ events }: { events: HistoryEvent[] }) {
  if (!events.length)
    return <p className="mt-6 text-[13px] text-[#6c718a]">Nothing recorded on this record.</p>;
  return (
    <ol className="ml-2 mt-6 space-y-6 border-l border-[#ebeaf2] pl-6 text-[13px]">
      {events.map((e, i) => (
        <li key={`${e.at}-${i}`} className="relative">
          <span className="absolute -left-[30px] top-1 h-2.5 w-2.5 rounded-full border-2 border-white bg-[#408dfb]" />
          <p>
            <span className="font-medium">{e.by || "Zoho Books"}</span>
            <span className="ml-2 text-[11px] text-[#6c718a]">{when(e.at)}</span>
          </p>
          <p className="mt-1.5 rounded-md bg-[#f9f9fb] px-3.5 py-2.5">{e.what}</p>
        </li>
      ))}
    </ol>
  );
}

function ApprovalLine({ r, onDetails }: { r: Rec; onDetails: () => void }) {
  if (!r["submitted_by"] && !r["approved_by"]) return null;
  const who = (label: string, name: unknown, ring: string) =>
    name ? (
      <span className="flex items-center gap-1.5">
        {label}
        <span className="flex h-[22px] max-w-[170px] items-center gap-2 rounded-full border border-[#ebeaf2] bg-[#f9f9fb] pr-2.5 text-[#21263c]">
          <span
            className={`flex h-5 w-5 shrink-0 items-center justify-center rounded border bg-[#e3e6ee] text-[10px] font-semibold ${ring}`}
          >
            {str(name)[0]?.toUpperCase()}
          </span>
          <span className="truncate">{str(name)}</span>
        </span>
      </span>
    ) : null;
  return (
    <div className="flex flex-wrap items-center gap-x-5 gap-y-2 text-xs text-[#6c718a]">
      {who("Submitted by:", r["submitted_by"], "border-transparent")}
      {who("Approved by:", r["approved_by"], "border-[#22b378]")}
      <button type="button" onClick={onDetails} className={`text-[13px] ${LINK}`}>
        View Approval Details
      </button>
    </div>
  );
}

/** Zoho's history with the Finance Hub's own audit lines in it (who saved what from here), oldest first. */
function withHubHistory(zoho: HistoryEvent[], hub: HubEvent[]): HistoryEvent[] {
  const time = (at: string) => new Date(at).getTime() || 0;
  return [...zoho, ...hub.map(hubEvent)].sort((a, b) => time(a.at) - time(b.at));
}

/** Zoho's "What's next?" strip on a draft or a bill waiting for approval; the step itself happens in Zoho. */
function WhatsNext({ status, link }: { status: string; link: string | null }) {
  const text =
    status === "draft"
      ? "Submit this Bill for approval in Zoho Books."
      : status === "pending_approval"
        ? "Bill is awaiting approval in Zoho Books."
        : null;
  if (!text) return null;
  return (
    <div className="flex flex-wrap items-center gap-2 rounded-md border border-[#ebeaf2] px-6 py-5 text-[13px] shadow-sm">
      <Sparkles className="h-4 w-4 text-[#7b5cf5]" />
      <span className="text-xs font-semibold">WHAT&apos;S NEXT?</span> {text}
      {link ? (
        <a
          href={link}
          target="_blank"
          rel="noreferrer"
          className="rounded bg-[#408dfb] px-2.5 py-1 text-white hover:bg-[#2f7ae5]"
        >
          Open in Zoho Books
        </a>
      ) : null}
    </div>
  );
}

/** Zoho's box of related records: one tab per kind with its count, opened with the arrow. */
function Related({ def, d }: { def: ModuleDef; d: Detail }) {
  const tabs = [
    { id: "vendor_payments", label: "Payments Made", refs: d.payments ?? [] },
    { id: "purchase_orders", label: "Purchase Orders", refs: d.purchase_orders ?? [] },
    { id: "purchase_receives", label: "Receives", refs: d.receives ?? [] },
    { id: "bills", label: "Bills", refs: d.bills ?? [] },
    { id: "vendor_credits", label: "Credits Applied", refs: d.credits ?? [] },
  ].filter((t) => t.refs.length);
  const [on, setOn] = useState<string | null>(null);
  if (!tabs.length) return null;
  const tab = tabs.find((t) => t.id === on);
  const applied = tab?.id !== "purchase_orders" && def.id !== "purchase_orders";
  const isPay = tab?.id === "vendor_payments";
  const th = "whitespace-nowrap px-2 py-2 font-semibold";
  return (
    <div className="rounded border border-[#ebeaf2] px-4 text-[13px]">
      <div className="flex items-center">
        <div className="flex flex-1 flex-wrap divide-x divide-[#ebeaf2]" role="tablist">
          {tabs.map((t) => (
            <button
              key={t.id}
              type="button"
              role="tab"
              aria-selected={t.id === on}
              onClick={() => setOn(t.id)}
              className="px-3 first:pl-0"
            >
              <span
                className={`block border-b-2 py-3 font-semibold ${t.id === on ? "border-[#408dfb] text-black" : "border-transparent text-[#4c526c]"}`}
              >
                {t.label}
                <span className="ml-1.5 rounded-full bg-[#ecf4ff] px-1.5 text-xs font-medium text-[#1c5bd9]">
                  {t.refs.length}
                </span>
              </span>
            </button>
          ))}
        </div>
        <button
          type="button"
          aria-label={tab ? "Hide related records" : "Show related records"}
          onClick={() => setOn(tab ? null : tabs[0]!.id)}
        >
          {tab ? <ChevronDown className="h-4 w-4" /> : <ChevronRight className="h-4 w-4" />}
        </button>
      </div>
      {tab ? (
        <div className="overflow-x-auto border-t border-[#ebeaf2] pb-2">
          <table className="w-full text-left">
            <thead className="bg-[#f9f9fb] text-[11px] uppercase text-[#6c718a]">
              <tr>
                <th className={th}>Date</th>
                <th className={th}>{RELATED_NUMBER[tab.id]}</th>
                {isPay ? <th className={th}>Reference#</th> : null}
                <th className={th}>Status</th>
                {isPay ? <th className={th}>Payment Mode</th> : null}
                {tab.id === "purchase_orders" ? null : (
                  <th className={`${th} text-right`}>Amount</th>
                )}
              </tr>
            </thead>
            <tbody>
              {tab.refs.map((x, i) => (
                <tr key={x.id ?? `z${i}`} className="border-b border-[#f3f3f8] last:border-0">
                  <td className="whitespace-nowrap px-2 py-2.5">{zDate(x.date)}</td>
                  <td className="px-2 py-2.5">
                    {x.id === null ? (
                      <span title="Not copied from Zoho Books yet">{x.number || "—"}</span>
                    ) : (
                      <Link
                        to="/purchases/$module"
                        params={{ module: tab.id }}
                        search={{ open: x.id }}
                        className={LINK}
                      >
                        {x.number || "—"}
                      </Link>
                    )}
                  </td>
                  {isPay ? <td className="px-2 py-2.5">{x.reference_number}</td> : null}
                  <td className={`px-2 py-2.5 ${TONE[statusTone(x.status)]}`}>
                    {statusLabel(x.status)}
                  </td>
                  {isPay ? <td className="px-2 py-2.5">{x.payment_mode}</td> : null}
                  {tab.id === "purchase_orders" ? null : (
                    <td className="whitespace-nowrap px-2 py-2.5 text-right">
                      {applied && x.amount_applied ? money(x.amount_applied) : money(x.total)}
                    </td>
                  )}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      ) : null}
    </div>
  );
}

const RELATED_NUMBER: Record<string, string> = {
  vendor_payments: "Payment #",
  purchase_orders: "Purchase Order#",
  purchase_receives: "Receive#",
  bills: "Bill#",
  vendor_credits: "Credit Note#",
};

// PDF / Print prints only the record (the document card), as Zoho's PDF view does.
const PRINT_CSS = `@media print {
  @page { margin: 10mm; }
  body * { visibility: hidden !important; }
  body :has(.pur-print) { display: block !important; position: static !important; height: auto !important;
    min-height: 0 !important; overflow: visible !important; }
  .pur-print, .pur-print * { visibility: visible !important; }
  .pur-print { position: absolute; inset: 0 auto auto 0; width: 100%; height: auto !important;
    overflow: visible !important; background: white !important; padding: 0 !important; }
  .pur-paper { box-shadow: none !important; max-width: none !important; padding: 24px 28px 0 !important; }
  .pur-paper .overflow-x-auto { overflow: visible !important; }
  .pur-print tr { break-inside: avoid; }
}`;

interface Attachment {
  file_name: string;
  file_type?: string | null;
  size?: string | null;
  uploaded_on?: string | null;
}

function when(at: string): string {
  const date = zDate(at);
  const time = /T(\d{2}):(\d{2})/.exec(at);
  if (!time) return date;
  const h = Number(time[1]);
  return `${date}, ${h % 12 === 0 ? 12 : h % 12}:${time[2]} ${h < 12 ? "AM" : "PM"}`;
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
