import { useCallback, useEffect, useMemo, useState, type ReactNode } from "react";
import { createFileRoute, Link, useNavigate } from "@tanstack/react-router";
import { useQuery } from "@tanstack/react-query";
import { ArrowDown, ArrowUp, ChevronsUpDown, Search, SlidersHorizontal, X } from "lucide-react";
import { ContactClientButton } from "@/components/collections/ContactClientDialog";
import { Pager } from "@/components/collections/Pager";
import { useAccountFilter, type AccountFilter } from "@/components/collections/AccountFilters";
import { AppShell } from "@/components/AppShell";
import { AmountInfo, ChannelBadge, RefreshButton } from "@/components/collections/Bits";
import type { AmountKey } from "@/lib/amount-definitions";
import { downloadCsv } from "@/lib/csv";
import { displayName, plural } from "@/lib/inbox-format";
import {
  aging,
  BUCKET_TONE,
  channelChips,
  clientSummary,
  dayDate,
  manilaToday,
  matchReason,
  money,
  invoiceCount,
  queueIndex,
  fixByInvoice,
  fixFor,
  reminderStatus,
  type EngineFix,
  statusOptions,
  sortClients,
  STATUS_LABEL,
  type ListClient,
  type SortKey,
  type StatusKey,
} from "@/lib/client-list";

// Clients: who to chase next. Totals on top, one toolbar, a sortable table (oldest debt first by default), cards on a
// phone. Every filter, the sort and the page live in the address, so a view can be bookmarked, shared and reloaded.

export const Route = createFileRoute("/clients/")({
  head: () => ({
    meta: [
      { title: "Clients | Rare Global Food Finance Hub" },
      {
        name: "description",
        content:
          "Every account with an open balance: what is owed, how late, where reminders stand, how to reach them.",
      },
    ],
  }),
  component: ClientsPage,
});

interface ClientRow extends ListClient {
  status: string;
  sales_person?: string;
  last_text_channel?: string;
  last_text_source?: string;
  last_call_source?: string;
  last_call_result?: string;
  reach?: { email: boolean; phone: boolean };
}
interface QueueRow {
  client_id: string;
  old_client_id?: string;
  reason?: string;
  queue_status: string;
  planned_day?: string;
  trigger_source?: string;
}

// ---- the address is the state -------------------------------------------------------------------------------------
type Age = "" | "overdue" | "1-30" | "31-90" | "90+" | "current";
type Reach = "" | "email" | "phone" | "none";
interface View {
  q: string;
  status: "" | StatusKey;
  age: Age;
  reach: Reach;
  src: string;
  sort: SortKey;
  dir: "asc" | "desc";
  page: number;
  size: number;
  acct: AccountFilter;
}
const DEFAULT: View = {
  q: "",
  status: "",
  age: "",
  reach: "",
  src: "",
  sort: "aging",
  dir: "desc",
  page: 0,
  size: 50,
  acct: { channel: "", sub_channel: "", status: "", level: "" },
};
const ACCT_PARAM: Record<keyof AccountFilter, string> = {
  channel: "ch",
  sub_channel: "sub",
  status: "cs",
  level: "lvl",
};
function readView(): View {
  if (typeof window === "undefined") return DEFAULT;
  const p = new URLSearchParams(window.location.search);
  const g = (k: string) => p.get(k) ?? "";
  const sort = g("sort") as SortKey;
  return {
    q: g("q"),
    status: (g("status") in STATUS_LABEL ? g("status") : "") as View["status"],
    age: (["overdue", "1-30", "31-90", "90+", "current"].includes(g("age")) ? g("age") : "") as Age,
    reach: (["email", "phone", "none"].includes(g("reach")) ? g("reach") : "") as Reach,
    src: g("src"),
    sort: ["aging", "amount", "overdue", "client", "last"].includes(sort) ? sort : "aging",
    dir: g("dir") === "asc" ? "asc" : "desc",
    page: Math.max(0, Number(g("page")) - 1 || 0),
    size: [25, 50, 100].includes(Number(g("size"))) ? Number(g("size")) : 50,
    acct: {
      channel: g(ACCT_PARAM.channel),
      sub_channel: g(ACCT_PARAM.sub_channel),
      status: g(ACCT_PARAM.status),
      level: g(ACCT_PARAM.level),
    },
  };
}
function writeView(v: View) {
  const p = new URLSearchParams();
  if (v.q) p.set("q", v.q);
  if (v.status) p.set("status", v.status);
  if (v.age) p.set("age", v.age);
  if (v.reach) p.set("reach", v.reach);
  if (v.src) p.set("src", v.src);
  if (v.sort !== "aging" || v.dir !== "desc") {
    p.set("sort", v.sort);
    p.set("dir", v.dir);
  }
  if (v.page) p.set("page", String(v.page + 1));
  if (v.size !== 50) p.set("size", String(v.size));
  for (const k of Object.keys(ACCT_PARAM) as (keyof AccountFilter)[])
    if (v.acct[k]) p.set(ACCT_PARAM[k], v.acct[k]);
  const qs = p.toString();
  window.history.replaceState(
    window.history.state,
    "",
    `${window.location.pathname}${qs ? `?${qs}` : ""}`,
  );
}
function useView() {
  const [view, setView] = useState<View>(readView);
  const update = useCallback((patch: Partial<View>) => {
    setView((v) => {
      // any change but paging goes back to page 1
      const next = { ...v, ...patch, page: "page" in patch ? (patch.page ?? 0) : 0 };
      writeView(next);
      return next;
    });
  }, []);
  return [view, update] as const;
}

const AGE_LABEL: Record<Exclude<Age, "">, string> = {
  overdue: "Overdue",
  "1-30": "1–30 days overdue",
  "31-90": "31–90 days overdue",
  "90+": "90+ days overdue",
  current: "Not yet due",
};
const REACH_LABEL: Record<Exclude<Reach, "">, string> = {
  email: "Reachable by email",
  phone: "Reachable by phone only",
  none: "No contact channel",
};

function useClients() {
  return useQuery({
    queryKey: ["clients-list"],
    queryFn: async () => {
      const r = await fetch("/api/clients-list");
      if (!r.ok) throw new Error("Clients fetch failed");
      return ((await r.json()).clients ?? []) as ClientRow[];
    },
    refetchInterval: 14400000,
  });
}

function ClientsPage() {
  const navigate = useNavigate();
  const [view, update] = useView();
  const [moreOpen, setMoreOpen] = useState(false);
  const { data, isLoading, isFetching, error, refetch, dataUpdatedAt } = useClients();
  const { data: queue } = useQuery({
    queryKey: ["reminder-queue-list"],
    queryFn: async () => {
      const r = await fetch("/api/reminder-queue-list");
      if (!r.ok) return [] as QueueRow[];
      return ((await r.json()).queue ?? []) as QueueRow[];
    },
    refetchInterval: 14400000,
  });
  // Why a client is not in this week's reminder list, from the engine's own checks of the Zoho data.
  const { data: engineFix } = useQuery({
    queryKey: ["engine-fix"],
    queryFn: async () => {
      const r = await fetch("/api/engine-fix");
      if (!r.ok) return [] as EngineFix[];
      return ((await r.json()).items ?? []) as EngineFix[];
    },
    staleTime: 300_000,
  });
  const byInvoice = useMemo(() => fixByInvoice(engineFix ?? []), [engineFix]);
  const fixOf = useCallback(
    (c: Pick<ClientRow, "invoice_numbers">) => fixFor(c, byInvoice),
    [byInvoice],
  );
  const account = useAccountFilter(data ?? [], {
    value: view.acct,
    onChange: (acct) => update({ acct }),
  });

  const today = manilaToday();
  const queueBy = useMemo(() => queueIndex(queue ?? []), [queue]);

  const allow = account.allow;
  const inScope = useMemo(() => (data ?? []).filter((c) => allow(c.client_id)), [data, allow]);
  const reach = (c: ClientRow): Reach => {
    const ch = channelChips(c);
    return ch.includes("Email") ? "email" : ch.length ? "phone" : "none";
  };
  const filtered = useMemo(() => {
    const q = view.q.trim().toLowerCase();
    const list = inScope.filter((c) => {
      if (q) {
        const hay = `${c.client_name} ${c.parent_name} ${c.contact_person} ${c.email} ${c.phone} ${c.invoice_numbers} ${c.sales_person ?? ""}`;
        if (!hay.toLowerCase().includes(q)) return false;
      }
      if (
        view.status &&
        reminderStatus(c, queueBy.get(c.client_id) ?? [], today, fixOf(c)).key !== view.status
      )
        return false;
      if (view.age) {
        const a = aging(c.due_date, today);
        if (view.age === "overdue" ? a.days <= 0 : a.bucket !== view.age) return false;
      }
      if (view.reach && reach(c) !== view.reach) return false;
      if (view.src && !(queueBy.get(c.client_id) ?? []).some((r) => r.trigger_source === view.src))
        return false;
      return true;
    });
    return sortClients(list, view.sort, view.dir);
  }, [inScope, view, queueBy, today, fixOf]);
  const summary = useMemo(
    () => clientSummary(filtered, queueBy, today),
    [filtered, queueBy, today],
  );

  const pageCount = Math.max(1, Math.ceil(filtered.length / view.size));
  const page = Math.min(view.page, pageCount - 1);
  const paged = filtered.slice(page * view.size, (page + 1) * view.size);
  useEffect(() => {
    if (page !== view.page) update({ page });
  }, [page, view.page, update]);

  const open = (c: ClientRow) =>
    navigate({ to: "/clients/$clientId", params: { clientId: c.client_id } });
  const chips: { label: string; clear: Partial<View> }[] = [
    view.status ? { label: STATUS_LABEL[view.status], clear: { status: "" } } : null,
    view.age ? { label: AGE_LABEL[view.age], clear: { age: "" } } : null,
    view.reach ? { label: REACH_LABEL[view.reach], clear: { reach: "" } } : null,
    view.src ? { label: `Source: ${view.src}`, clear: { src: "" } } : null,
    ...(Object.keys(view.acct) as (keyof AccountFilter)[])
      .filter((k) => view.acct[k])
      .map((k) => ({
        label: `${account.fields.find((f) => f.key === k)?.label ?? k}: ${view.acct[k]}`,
        clear: { acct: { ...view.acct, [k]: "" } },
      })),
  ].filter(Boolean) as { label: string; clear: Partial<View> }[];
  const moreCount = [view.reach, view.src, ...Object.values(view.acct)].filter(Boolean).length;
  const setSort = (key: SortKey) =>
    update(
      view.sort === key
        ? { sort: key, dir: view.dir === "desc" ? "asc" : "desc" }
        : { sort: key, dir: key === "client" ? "asc" : "desc" },
    );

  return (
    <AppShell
      title="Clients"
      subtitle={
        dataUpdatedAt
          ? `Accounts with an open balance · updated ${new Date(dataUpdatedAt).toLocaleTimeString("en-PH", { hour: "numeric", minute: "2-digit" })}`
          : "Accounts with an open balance"
      }
      actions={
        <div className="flex items-center gap-2">
          <RefreshButton isFetching={isFetching} onRefresh={() => refetch()} />
          <button
            type="button"
            onClick={() => exportCsv(filtered)}
            className="h-8 rounded-lg border border-border px-3 text-sm font-semibold hover:bg-muted"
          >
            Export CSV
          </button>
        </div>
      }
    >
      <div className="mx-auto max-w-[1440px]">
        {/* Totals for what is shown */}
        <section aria-label="Totals" className="grid grid-cols-2 gap-3 lg:grid-cols-4">
          <Total
            label="Total overdue"
            info="overdue"
            value={isLoading ? "…" : money(summary.overdue)}
            hint={
              isLoading
                ? ""
                : `${plural(summary.overdueClients, "client")} · of ${money(summary.outstanding)} outstanding`
            }
            active={view.age === "overdue"}
            onClick={() => update({ age: view.age === "overdue" ? "" : "overdue" })}
          />
          <Total
            label="90+ days overdue"
            info="over90"
            value={isLoading ? "…" : money(summary.over90.amount)}
            hint={isLoading ? "" : plural(summary.over90.count, "client")}
            tone="text-danger-strong"
            active={view.age === "90+"}
            onClick={() => update({ age: view.age === "90+" ? "" : "90+" })}
          />
          <Total
            label="No contact channel"
            value={isLoading ? "…" : String(summary.noContact)}
            hint="fix in Contacts to fix"
            active={view.reach === "none"}
            onClick={() => update({ reach: view.reach === "none" ? "" : "none" })}
          />
          <Total
            label="Pending approval"
            value={isLoading ? "…" : String(summary.awaiting)}
            hint="this week"
            tone="text-warning-strong"
            active={view.status === "awaiting"}
            onClick={() => update({ status: view.status === "awaiting" ? "" : "awaiting" })}
          />
        </section>

        {/* One toolbar */}
        <div className="surface-card mt-4 p-3">
          <div className="flex flex-wrap items-center gap-2">
            <label className="relative w-full sm:w-80">
              <Search className="pointer-events-none absolute left-2.5 top-2.5 h-4 w-4 text-muted-foreground" />
              <input
                type="search"
                aria-label="Search clients"
                placeholder="Client, contact, invoice, phone…"
                value={view.q}
                onChange={(e) => update({ q: e.target.value })}
                className="h-9 w-full rounded-lg border border-input bg-background pl-8 pr-3 text-sm"
              />
            </label>
            <Select
              label="Reminder status"
              value={view.status}
              onChange={(v) => update({ status: v as View["status"] })}
              options={[
                ["", "Any reminder status"],
                ...statusOptions(inScope, queueBy, today, view.status, fixOf).map(
                  ([k, label, n]) => [k, `${label} (${n})`] as [string, string],
                ),
              ]}
            />
            <Select
              label="Aging"
              value={view.age}
              onChange={(v) => update({ age: v as Age })}
              options={[["", "Any age"], ...Object.entries(AGE_LABEL)]}
            />
            <button
              type="button"
              aria-expanded={moreOpen}
              onClick={() => setMoreOpen(!moreOpen)}
              className="inline-flex h-9 items-center gap-1.5 rounded-lg border border-input px-3 text-sm font-semibold hover:bg-muted"
            >
              <SlidersHorizontal className="h-4 w-4" />
              More filters{moreCount ? ` (${moreCount})` : ""}
            </button>
            <span className="ml-auto text-sm text-muted-foreground" aria-live="polite">
              {isLoading ? "Loading…" : `${filtered.length} of ${inScope.length} clients`}
            </span>
          </div>
          {moreOpen ? (
            <div className="mt-3 flex flex-wrap items-end gap-2 border-t border-border pt-3">
              {account.fields
                .filter((f) => f.key !== "level")
                .map((f) => (
                  <Select
                    key={f.key}
                    label={f.label}
                    value={view.acct[f.key]}
                    onChange={(v) => update({ acct: { ...view.acct, [f.key]: v } })}
                    options={[["", "All"], ...f.options.map((o) => [o, o] as [string, string])]}
                    visibleLabel
                  />
                ))}
              {account.unmatched ? (
                <p className="w-full text-xs text-muted-foreground">
                  {plural(account.unmatched, "client")} have no linked CRM account and only show
                  with no account filter set.
                </p>
              ) : null}
            </div>
          ) : null}
          {chips.length ? (
            <div className="mt-3 flex flex-wrap items-center gap-1.5">
              {chips.map((c) => (
                <span
                  key={c.label}
                  className="inline-flex items-center gap-1 rounded-full bg-muted py-0.5 pl-2.5 pr-1 text-xs font-semibold"
                >
                  {c.label}
                  <button
                    type="button"
                    aria-label={`Remove filter: ${c.label}`}
                    onClick={() => update(c.clear)}
                    className="rounded-full p-0.5 hover:bg-background"
                  >
                    <X className="h-3 w-3" />
                  </button>
                </span>
              ))}
              <button
                type="button"
                onClick={() =>
                  update({ status: "", age: "", reach: "", src: "", acct: DEFAULT.acct })
                }
                className="text-xs font-semibold text-primary underline"
              >
                Clear all
              </button>
            </div>
          ) : null}
        </div>

        {error ? (
          <p className="surface-card mt-4 p-4 text-sm text-destructive">
            Could not load clients.{" "}
            <button type="button" className="underline" onClick={() => refetch()}>
              Try again
            </button>
          </p>
        ) : null}

        {/* Table (tablet and up) */}
        <div className="surface-card mt-4 hidden overflow-hidden md:block">
          <div className="max-h-[70vh] overflow-auto">
            <table className="w-full text-sm">
              <thead className="sticky top-0 z-[1] bg-card">
                <tr className="border-b border-border text-left text-[11px] uppercase tracking-wider text-muted-foreground">
                  <SortHead label="Client" k="client" view={view} onSort={setSort} />
                  <SortHead
                    label="Overdue"
                    k="overdue"
                    view={view}
                    onSort={setSort}
                    right
                    info="overdue"
                  />
                  <th className="px-4 py-2.5 text-right font-semibold">
                    Not yet due{" "}
                    <span className="normal-case">
                      <AmountInfo kind="notYetDue" align="right" />
                    </span>
                  </th>
                  <SortHead
                    label="Total outstanding"
                    k="amount"
                    view={view}
                    onSort={setSort}
                    right
                    info="outstanding"
                  />
                  <SortHead label="Aging" k="aging" view={view} onSort={setSort} />
                  <th className="px-4 py-2.5 font-semibold">Reminder status</th>
                  <SortHead label="Last contact" k="last" view={view} onSort={setSort} />
                  <th className="px-4 py-2.5 font-semibold">Reach</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-border">
                {isLoading ? <LoadingRows /> : null}
                {paged.map((c) => {
                  const a = aging(c.due_date, today);
                  const st = reminderStatus(c, queueBy.get(c.client_id) ?? [], today, fixOf(c));
                  const why = matchReason(c, view.q);
                  return (
                    <tr
                      key={c.client_id}
                      data-testid="client-row"
                      onClick={(e) => {
                        if (!(e.target as HTMLElement).closest("a,button")) open(c);
                      }}
                      className="cursor-pointer hover:bg-muted/50"
                    >
                      <td className="max-w-[320px] px-4 py-3">
                        <Link
                          to="/clients/$clientId"
                          params={{ clientId: c.client_id }}
                          className="font-semibold text-foreground hover:underline"
                        >
                          <span data-testid="row-name">{displayName(c.client_name)}</span>
                        </Link>
                        <SalesLine c={c} />
                        {why ? <p className="text-xs italic text-muted-foreground">{why}</p> : null}
                      </td>
                      <td className="whitespace-nowrap px-4 py-3 text-right font-semibold tabular-nums text-danger-strong">
                        {money(Number(c.overdue_total || 0))}
                      </td>
                      <td className="whitespace-nowrap px-4 py-3 text-right tabular-nums text-muted-foreground">
                        {money(Number(c.current_total || 0))}
                      </td>
                      <td className="whitespace-nowrap px-4 py-3 text-right tabular-nums">
                        <span className="font-semibold">{money(c.collection_amount)}</span>
                        <span className="block text-xs text-muted-foreground">
                          {plural(invoiceCount(c), "invoice")}
                        </span>
                      </td>
                      <td className="whitespace-nowrap px-4 py-3">
                        <span className="block text-[13px]">{dayDate(c.due_date)}</span>
                        <span
                          className={`mt-0.5 inline-block rounded-full px-2 py-0.5 text-xs font-semibold ${BUCKET_TONE[a.bucket]}`}
                        >
                          {a.text}
                        </span>
                      </td>
                      <td className="px-4 py-3">
                        <span
                          title={st.hint}
                          className={`whitespace-nowrap rounded-full px-2 py-0.5 text-xs font-semibold ${st.tone}`}
                        >
                          {st.label}
                        </span>
                        <StatusDetail st={st} />
                      </td>
                      <td className="px-4 py-3 text-[13px]">
                        <LastContact c={c} />
                      </td>
                      <td className="px-4 py-3">
                        <Reach c={c} />
                      </td>
                    </tr>
                  );
                })}
                {!isLoading && filtered.length === 0 ? (
                  <tr>
                    <td colSpan={8}>
                      <Empty view={view} update={update} />
                    </td>
                  </tr>
                ) : null}
              </tbody>
            </table>
          </div>
          <Pager
            total={filtered.length}
            page={page}
            pageSize={view.size}
            onPage={(p) => update({ page: p })}
            onPageSize={(n) => update({ size: n })}
          />
        </div>

        {/* Cards (phones) */}
        <div className="mt-4 space-y-3 md:hidden">
          {isLoading ? <p className="text-sm text-muted-foreground">Loading clients…</p> : null}
          {paged.map((c) => {
            const a = aging(c.due_date, today);
            const st = reminderStatus(c, queueBy.get(c.client_id) ?? [], today, fixOf(c));
            return (
              <article key={c.client_id} data-testid="client-card" className="surface-card p-4">
                <div className="flex items-start justify-between gap-3">
                  <Link
                    to="/clients/$clientId"
                    params={{ clientId: c.client_id }}
                    className="min-w-0 font-semibold text-foreground"
                  >
                    {displayName(c.client_name)}
                  </Link>
                  <span className="shrink-0 text-xl font-semibold tabular-nums">
                    {money(c.collection_amount)}
                  </span>
                </div>
                <p className="mt-1 text-xs text-muted-foreground">
                  {money(Number(c.overdue_total || 0))} overdue ·{" "}
                  {money(Number(c.current_total || 0))} not yet due ·{" "}
                  {plural(invoiceCount(c), "invoice")}
                </p>
                <SalesLine c={c} />
                <div className="mt-2 flex flex-wrap gap-1.5 text-xs font-semibold">
                  <span className={`rounded-full px-2 py-0.5 ${BUCKET_TONE[a.bucket]}`}>
                    {a.text}
                  </span>
                  <span title={st.hint} className={`rounded-full px-2 py-0.5 ${st.tone}`}>
                    {st.label}
                  </span>
                </div>
                <StatusDetail st={st} />
                <div className="mt-2 text-xs text-muted-foreground">
                  <LastContact c={c} compact />
                </div>
                <div className="mt-3">
                  <ContactClientButton
                    client={contactOf(c)}
                    wide
                    amountDue={c.collection_amount}
                    dueDate={c.due_date}
                  />
                </div>
              </article>
            );
          })}
          {!isLoading && filtered.length === 0 ? (
            <div className="surface-card">
              <Empty view={view} update={update} />
            </div>
          ) : null}
          {filtered.length > view.size ? (
            <Pager
              total={filtered.length}
              page={page}
              pageSize={view.size}
              onPage={(p) => update({ page: p })}
              onPageSize={(n) => update({ size: n })}
            />
          ) : null}
        </div>
      </div>
    </AppShell>
  );
}

const CHANNEL_ID: Record<string, string> = {
  Email: "email",
  SMS: "sms",
  Viber: "viber",
  WhatsApp: "whatsapp",
  Call: "voice",
};

const contactOf = (c: ClientRow) => ({
  client_id: c.client_id,
  client_name: c.parent_name || c.client_name,
  contact_person: c.contact_person,
  email: c.email,
  phone: c.phone,
});

function Total({
  label,
  value,
  hint,
  tone = "text-foreground",
  active,
  onClick,
  info,
}: {
  info?: AmountKey;
  label: string;
  value: string;
  hint: string;
  tone?: string;
  active: boolean;
  onClick: () => void;
}) {
  const card = (
    <button
      type="button"
      aria-pressed={active}
      onClick={onClick}
      className={`surface-card h-full w-full px-4 py-3 text-left hover:bg-muted/40 ${info ? "pr-9" : ""} ${active ? "ring-2 ring-primary" : ""}`}
    >
      <span className="block text-[11px] font-semibold uppercase tracking-wider text-muted-foreground">
        {label}
      </span>
      <span className={`mt-1 block truncate text-lg font-bold tabular-nums sm:text-[22px] ${tone}`}>
        {value}
      </span>
      <span className="block text-xs text-muted-foreground">{hint}</span>
    </button>
  );
  if (!info) return card;
  return (
    <div className="relative">
      {card}
      <span className="absolute right-3 top-3">
        <AmountInfo kind={info} align="right" />
      </span>
    </div>
  );
}

function Select({
  label,
  value,
  onChange,
  options,
  visibleLabel = false,
}: {
  label: string;
  value: string;
  onChange: (v: string) => void;
  options: [string, string][];
  visibleLabel?: boolean;
}) {
  const select = (
    <select
      aria-label={label}
      value={value}
      onChange={(e) => onChange(e.target.value)}
      className="h-9 rounded-lg border border-input bg-background px-2.5 text-sm focus:outline-none focus:ring-2 focus:ring-primary/40"
    >
      {options.map(([v, l]) => (
        <option key={v} value={v}>
          {l}
        </option>
      ))}
    </select>
  );
  return visibleLabel ? (
    <label className="flex flex-col gap-1 text-xs font-semibold text-muted-foreground">
      {label}
      {select}
    </label>
  ) : (
    select
  );
}

function SortHead({
  label,
  k,
  view,
  onSort,
  right = false,
  info,
}: {
  info?: AmountKey;
  label: string;
  k: SortKey;
  view: View;
  onSort: (k: SortKey) => void;
  right?: boolean;
}) {
  const on = view.sort === k;
  const Icon = !on ? ChevronsUpDown : view.dir === "asc" ? ArrowUp : ArrowDown;
  return (
    <th
      aria-sort={on ? (view.dir === "asc" ? "ascending" : "descending") : "none"}
      className={`px-4 py-2.5 font-semibold ${right ? "text-right" : ""}`}
    >
      <button
        type="button"
        onClick={() => onSort(k)}
        className={`inline-flex items-center gap-1 uppercase tracking-wider hover:text-foreground ${on ? "text-foreground" : ""}`}
      >
        {label}
        <Icon className="h-3 w-3" aria-hidden />
      </button>
      {info ? (
        <span className="ml-0.5 normal-case">
          <AmountInfo kind={info} align={right ? "right" : "left"} />
        </span>
      ) : null}
    </th>
  );
}

/** Under the status: how far an approved reminder got, or why the client is not contacted (also on hover). */
function StatusDetail({ st }: { st: ReturnType<typeof reminderStatus> }) {
  const text = st.key === "approved" ? st.detail : st.key === "awaiting" ? "" : st.hint;
  if (!text) return null;
  const alert = st.detail === "Failed to send" || st.detail === "Call not reached";
  return (
    <p
      className={`mt-1 max-w-[16rem] text-[11px] leading-snug ${alert ? "font-semibold text-danger-strong" : "text-muted-foreground"}`}
    >
      {text}
    </p>
  );
}

/** Under the client's name: only the salesperson (the rest is on the client's page). */
function SalesLine({ c }: { c: ClientRow }) {
  const sales = (c.sales_person || "").trim();
  return sales ? <p className="text-xs text-muted-foreground">Sales: {sales}</p> : null;
}

function Reach({ c }: { c: ClientRow }) {
  const ch = channelChips(c);
  return (
    <div className="flex items-center gap-2 whitespace-nowrap">
      {ch.length ? (
        <span title={ch.join(", ")} className="flex items-center gap-1">
          <ChannelBadge channel={CHANNEL_ID[ch[0]!] ?? ch[0]!} />
          {ch.length > 1 ? (
            <span className="text-xs font-semibold text-muted-foreground">+{ch.length - 1}</span>
          ) : null}
        </span>
      ) : (
        <span className="text-xs text-muted-foreground">No contact channel</span>
      )}
      <ContactClientButton
        client={contactOf(c)}
        amountDue={c.collection_amount}
        dueDate={c.due_date}
      />
    </div>
  );
}

function LastContact({ c, compact = false }: { c: ClientRow; compact?: boolean }) {
  const when = (v?: string) =>
    v
      ? new Date(v).toLocaleString("en-PH", {
          timeZone: "Asia/Manila",
          day: "numeric",
          month: "short",
          hour: "numeric",
          minute: "2-digit",
        })
      : "";
  if (!c.last_text_at && !c.last_call_at)
    return <span className="text-muted-foreground">Not contacted yet</span>;
  const text = c.last_text_at
    ? `${{ SMS: "SMS", VIBER: "Viber", WHATSAPP: "WhatsApp" }[c.last_text_channel ?? ""] ?? "Email"} ${when(c.last_text_at)}`
    : "";
  const call = c.last_call_at
    ? `Call ${when(c.last_call_at)}${c.last_call_result ? ` · ${c.last_call_result}` : ""}`
    : "";
  if (compact) return <span>{[text, call].filter(Boolean).join(" · ")}</span>;
  return (
    <div className="space-y-0.5">
      {text ? <p>{text}</p> : null}
      {call ? <p className="text-muted-foreground">{call}</p> : null}
    </div>
  );
}

function LoadingRows() {
  return (
    <>
      {Array.from({ length: 6 }, (_, i) => (
        <tr key={i} aria-hidden>
          {Array.from({ length: 6 }, (__, j) => (
            <td key={j} className="px-4 py-4">
              <div className="h-3.5 animate-pulse rounded bg-muted" />
            </td>
          ))}
        </tr>
      ))}
    </>
  );
}

function Empty({ view, update }: { view: View; update: (p: Partial<View>) => void }): ReactNode {
  return (
    <div className="px-4 py-10 text-center text-sm text-muted-foreground">
      <p>{view.q ? `No clients match “${view.q}”.` : "No clients match these filters."}</p>
      <div className="mt-3 flex justify-center gap-3">
        {view.q ? (
          <button
            type="button"
            className="font-semibold text-primary underline"
            onClick={() => update({ q: "" })}
          >
            Clear search
          </button>
        ) : null}
        <button
          type="button"
          className="font-semibold text-primary underline"
          onClick={() => update({ status: "", age: "", reach: "", src: "", acct: DEFAULT.acct })}
        >
          Clear filters
        </button>
      </div>
    </div>
  );
}

function exportCsv(list: ClientRow[]) {
  downloadCsv(
    "clients",
    [
      "Client",
      "Parent",
      "Contact",
      "Email",
      "Phone",
      "Total outstanding",
      "Overdue",
      "Not yet due",
      "Credit terms",
      "Credit limit",
      "AR owner",
      "Due date",
      "Sales person",
      "Promise until",
      "AR handling until",
      "Invoices",
      "Last text",
      "Last text by",
      "Last call",
      "Last call by",
      "Last call result",
    ],
    list.map((c) => [
      c.client_name,
      c.parent_name ?? "",
      c.contact_person,
      c.email,
      c.phone,
      c.collection_amount,
      c.overdue_total ?? "",
      c.current_total ?? "",
      c.credit_terms ?? "",
      c.credit_limit ?? "",
      c.ar_owner ?? "",
      c.due_date,
      c.sales_person ?? "",
      c.promise_suppressed_until ?? "",
      c.ar_handoff_until ?? "",
      c.invoice_numbers,
      ((c.last_text_channel || "") + " " + (c.last_text_at || "")).trim(),
      c.last_text_source ?? "",
      c.last_call_at ?? "",
      c.last_call_source ?? "",
      c.last_call_result ?? "",
    ]),
  );
}
