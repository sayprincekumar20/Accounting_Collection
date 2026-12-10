import { Lock } from "lucide-react";
import { nextAttemptLabel } from "@/lib/retry-schedule";
import { Fragment, useEffect, useMemo, useState } from "react";
import { useAccountFilter } from "@/components/collections/AccountFilters";
import { createFileRoute } from "@tanstack/react-router";
import { SkeletonRows } from "@/components/collections/Skeleton";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { AppShell } from "@/components/AppShell";
import { Panel, StatCard, RefreshButton } from "@/components/collections/Bits";
import { downloadCsv } from "@/lib/csv";
import { ownerName } from "@/lib/owner";
import { ScheduleLine } from "@/components/collections/ScheduleBadge";
import { CreditLine } from "@/components/collections/CreditLine";
import { Pager } from "@/components/collections/Pager";
import { InvoiceTable, InvoiceToggle } from "@/components/collections/InvoiceTable";
import { StatementHistory } from "@/components/collections/StatementHistory";
import { StatementActions } from "@/components/collections/StatementActions";

export const Route = createFileRoute("/approvals")({
  validateSearch: (search: Record<string, unknown>): { tab?: "multibranch" } =>
    search["tab"] === "multibranch" ? { tab: "multibranch" } : {},
  head: () => ({ meta: [{ title: "Contact Approvals | Rare Global Food Collections" }] }),
  component: ApprovalsPage,
});

interface Invoice {
  branch: string;
  number: string;
  date: string;
  due: string;
  amount: number;
  balance: number;
  status: string;
  po: string;
  counter?: string;
  /** Unticked at the last approval: not sent this cycle. */
  excluded?: boolean;
}
interface Item {
  credit_terms?: string;
  credit_limit?: number | null;
  collection_schedule?: string;
  client_id: string;
  client_name: string;
  parent_name: string;
  segment: string;
  sales_person: string;
  ar_owner: string;
  contact_person: string;
  phone: string;
  email: string;
  overdue: number;
  current: number;
  total: number;
  due_date: string;
  promise_until: string;
  ar_handoff_until: string;
  refreshed_at: string;
  pdf_file_id?: string;
  pdf_generated_at?: string;
  invoices: Invoice[];
  invoice_plan?: Record<string, { pdf: boolean; text: boolean; call: boolean }>;
  approved: boolean;
  approved_by: string;
  approved_at: string;
  approval_note: string;
  allow_multibranch?: boolean;
  branch_count: number;
  multibranch: boolean;
  sales_team: boolean | null;
  approval_expired: boolean;
  text_this_cycle: boolean;
  call_this_cycle: boolean;
  last_text_at: string;
  last_text_channel: string;
  last_text_source: string;
  last_call_at: string;
  last_call_source: string;
  last_call_result: string;
  next_retry_at?: string;
  retry_reason?: string;
}

const peso = (v: number) =>
  "PHP " +
  Number(v || 0).toLocaleString("en-PH", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
const day = (v: string) =>
  v
    ? new Date(v).toLocaleDateString("en-PH", { month: "short", day: "numeric", year: "numeric" })
    : "";
const when = (v: string) =>
  v
    ? new Date(v).toLocaleString("en-PH", {
        month: "short",
        day: "numeric",
        hour: "numeric",
        minute: "2-digit",
      })
    : "";
const future = (v: string) => !!v && new Date(v).getTime() >= new Date().setHours(0, 0, 0, 0);

function ApprovalsPage() {
  const { tab } = Route.useSearch();
  const qc = useQueryClient();
  const { data, isLoading, isFetching, error, refetch } = useQuery({
    queryKey: ["contact-approvals"],
    queryFn: async () => {
      const r = await fetch("/api/contact-approvals");
      if (!r.ok) throw new Error("Approvals fetch failed");
      return ((await r.json()).items ?? []) as Item[];
    },
    refetchInterval: 600000,
  });
  // Other accounts (owner not in the Sales Team, internal Rare accounts, employee-owned) are never contacted:
  // they are on Reminders > Other accounts, not here.
  const accountFilter = useAccountFilter(data ?? []);
  const allowByAccount = accountFilter.allow;
  const all = useMemo(
    () => (data ?? []).filter((i) => i.sales_team !== false && allowByAccount(i.client_id)),
    [data, allowByAccount],
  );
  // 5+ branch accounts are never texted or called (AR handles them): not in the approval list, shown apart.
  const items = useMemo(() => all.filter((i) => !i.multibranch), [all]);
  const multibranch = useMemo(() => all.filter((i) => i.multibranch), [all]);
  const [status, setStatus] = useState<"PENDING" | "APPROVED" | "ALL">("PENDING");
  const [overdueOnly, setOverdueOnly] = useState(false);
  // Two blocks: clients with overdue invoices, and clients with only current (not yet due) invoices.
  const [kind, setKind] = useState<"OVERDUE" | "CURRENT" | "MULTI">(
    tab === "multibranch" ? "MULTI" : "OVERDUE",
  );
  const [page, setPage] = useState(0);
  const [pageSize, setPageSize] = useState(50);
  const [q, setQ] = useState("");
  const [selected, setSelected] = useState<Set<string>>(new Set());
  const [open, setOpen] = useState<string | null>(null);
  const [name, setName] = useState("");
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState("");
  useEffect(() => {
    try {
      setName(sessionStorage.getItem("rgf-handler-name") || "");
    } catch {
      // ignore
    }
  }, []);

  const visible = items.filter(
    (i) =>
      (kind === "OVERDUE" ? i.overdue > 0 : i.overdue <= 0) &&
      (status === "ALL" || (status === "APPROVED" ? i.approved : !i.approved)) &&
      (!overdueOnly || i.overdue > 0) &&
      (!q ||
        `${i.client_name} ${i.parent_name} ${i.contact_person} ${i.phone} ${i.email} ${i.sales_person} ${i.ar_owner}`
          .toLowerCase()
          .includes(q.toLowerCase())),
  );
  const overdueCount = items.filter((i) => i.overdue > 0).length;
  const currentOnlyCount = items.filter((i) => i.overdue <= 0).length;
  const paged = visible.slice(page * pageSize, (page + 1) * pageSize);
  useEffect(() => {
    setPage(0);
  }, [kind, status, q, overdueOnly, pageSize]);
  // Data cycle: the weekly refresh is the earliest 'Data from Zoho' time; later ones were refreshed since
  // (contact now / pre-send on the client's collection day).
  const refreshTimes = all.map((i) => new Date(i.refreshed_at).getTime()).filter((t) => t > 0);
  const weeklyAt = refreshTimes.length ? Math.min(...refreshTimes) : 0;
  const refreshedSince = refreshTimes.filter((t) => t - weeklyAt > 3 * 3600000).length;
  const manilaNow = new Date(Date.now() + 8 * 3600000);
  const cycleStartMs = Date.UTC(
    manilaNow.getUTCFullYear(),
    manilaNow.getUTCMonth(),
    manilaNow.getUTCDate() - ((manilaNow.getUTCDay() - 3 + 7) % 7),
  );
  const cycleDay = (ms: number) =>
    new Date(ms).toLocaleDateString("en-PH", {
      weekday: "short",
      month: "short",
      day: "numeric",
      timeZone: "UTC",
    });
  const pending = items.filter((i) => !i.approved);
  const approved = items.filter((i) => i.approved);

  const askName = () => {
    let who = name.trim();
    if (!who) {
      const entered = window.prompt("Your name (recorded as 'approved by'):", "");
      if (entered === null || !entered.trim()) return "";
      who = entered.trim();
      setName(who);
      try {
        sessionStorage.setItem("rgf-handler-name", who);
      } catch {
        // ignore
      }
    }
    return who;
  };

  // 5+ branch accounts: approve (5+ branches allowed) and start the contact right away (same as /call).
  const [openMulti, setOpenMulti] = useState<string | null>(null);
  // Contact approved clients now (replaces the Zoho Cliq /call): same process and checks.
  async function contactNow(list: Item[]) {
    setMsg("");
    const ok = list.filter((i) => i.approved);
    if (!ok.length) {
      setMsg("Select approved clients first (only clients approved this cycle can be contacted).");
      return;
    }
    const who = askName();
    if (!who) return;
    if (
      !window.confirm(
        `Contact now ${ok.length} approved client(s)?\n\n${ok.map((i) => "- " + i.client_name).join("\n")}\n\nEach gets a fresh statement (email, or Viber with SMS fallback) and a call from Grace.`,
      )
    )
      return;
    setBusy(true);
    try {
      const r = await fetch("/api/contact-now", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          requested_by: who,
          names: ok.slice(0, 20).map((i) => i.client_name),
        }),
      });
      const out = (await r.json().catch(() => ({}))) as {
        reply?: string;
        error?: string;
        detail?: string;
      };
      if (!r.ok) throw new Error(out.detail || out.error || "Starting the contact failed");
      setMsg("Started. " + (out.reply || "Results will appear on the Notifications page."));
      await qc.invalidateQueries({ queryKey: ["contact-approvals"] });
    } catch (e) {
      setMsg(e instanceof Error ? e.message : "Failed");
    } finally {
      setBusy(false);
    }
  }

  // INVOICE SELECTION: every invoice is ticked by default; unticked ones are not sent this cycle (statement,
  // texts, email, Grace's call, AI replies). Starts from the saved selection; at least one invoice stays ticked.
  const [unticked, setUnticked] = useState<Record<string, Set<string>>>({});
  const savedUnticked = (i: Item) =>
    new Set(i.invoices.filter((v) => v.excluded).map((v) => v.number));
  const untickedOf = (i: Item) => unticked[i.client_id] ?? savedUnticked(i);
  const selectionChanged = (i: Item) => {
    const a = untickedOf(i);
    const b = savedUnticked(i);
    return a.size !== b.size || [...a].some((x) => !b.has(x));
  };
  const toggleInvoice = (i: Item, num: string) => {
    const next = new Set(untickedOf(i));
    if (next.has(num)) next.delete(num);
    else {
      if (i.invoices.filter((v) => !next.has(v.number)).length <= 1) {
        setMsg(`${i.client_name}: at least one invoice must stay selected.`);
        return;
      }
      next.add(num);
    }
    setMsg("");
    setUnticked((prev) => ({ ...prev, [i.client_id]: next }));
  };
  // CHANNELS PER INVOICE: what the agents may do for each ticked invoice (PDF statement, text, call). Default: all.
  type Choice = { pdf: boolean; text: boolean; call: boolean };
  const [plan, setPlan] = useState<Record<string, Record<string, Choice>>>({});
  const choiceOf = (i: Item, num: string): Choice =>
    plan[i.client_id]?.[num] ?? i.invoice_plan?.[num] ?? { pdf: true, text: true, call: true };
  const toggleChannel = (i: Item, num: string, ch: keyof Choice) => {
    const now = choiceOf(i, num);
    setPlan((prev) => ({
      ...prev,
      [i.client_id]: { ...(prev[i.client_id] ?? {}), [num]: { ...now, [ch]: !now[ch] } },
    }));
  };
  // 5+ BRANCHES: text and call stay locked unless Accounting unlocks the client. The unlock is saved together with
  // the approval and ends with the cycle (the next cycle starts locked again).
  const [unlockLocal, setUnlockLocal] = useState<Record<string, boolean>>({});
  const unlockedOf = (i: Item) => unlockLocal[i.client_id] ?? i.allow_multibranch === true;
  const channelsFor = (i: Item) => ({
    choiceOf: (n: string) => choiceOf(i, n),
    onToggle: (n: string, ch: keyof Choice) => {
      toggleChannel(i, n, ch);
    },
    pdfOnly: i.multibranch && !unlockedOf(i),
  });
  // Sent only when Accounting changed a choice for this client: otherwise the save stays as before.
  const planToSend = (i: Item) =>
    plan[i.client_id]
      ? Object.fromEntries(
          i.invoices
            .filter((v) => !untickedOf(i).has(v.number))
            .map((v) => [v.number, choiceOf(i, v.number)]),
        )
      : undefined;
  const sentAmount = (i: Item) =>
    i.invoices.filter((v) => !untickedOf(i).has(v.number)).reduce((t, v) => t + v.balance, 0);

  async function save(list: Item[], approve: boolean) {
    setMsg("");
    if (!list.length) return;
    const who = askName();
    if (!who) return;
    let note = "";
    if (!approve) {
      const n = window.prompt(
        "Why remove the approval? (optional, e.g. 'payment plan agreed, do not contact')",
        "",
      );
      if (n === null) return;
      note = n;
    }
    setBusy(true);
    try {
      const r = await fetch("/api/contact-approvals", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          approved_by: who,
          items: list.map((i) => ({
            client_id: i.client_id,
            client_name: i.client_name,
            approved: approve,
            note,
            ...(approve && i.multibranch ? { allow_multibranch: unlockedOf(i) } : {}),
            ...(approve ? { excluded_invoices: [...untickedOf(i)] } : {}),
            ...(approve && planToSend(i) ? { invoice_plan: planToSend(i) } : {}),
          })),
        }),
      });
      if (!r.ok) {
        const b = (await r.json().catch(() => ({}))) as { detail?: string; error?: string };
        throw new Error(b.detail || b.error || "Save failed");
      }
      setSelected(new Set());
      setUnticked((prev) => {
        const n = { ...prev };
        for (const i of list) delete n[i.client_id];
        return n;
      });
      setPlan((prev) => {
        const n = { ...prev };
        for (const i of list) delete n[i.client_id];
        return n;
      });
      setUnlockLocal((prev) => {
        const n = { ...prev };
        for (const i of list) delete n[i.client_id];
        return n;
      });
      setMsg(`${approve ? "Approved" : "Approval removed for"} ${list.length} client(s).`);
      await qc.invalidateQueries({ queryKey: ["contact-approvals"] });
    } catch (e) {
      setMsg(e instanceof Error ? e.message : "Save failed");
    } finally {
      setBusy(false);
    }
  }

  const toggle = (id: string) =>
    setSelected((prev) => {
      const n = new Set(prev);
      if (n.has(id)) n.delete(id);
      else n.add(id);
      return n;
    });
  const allVisibleSelected = visible.length > 0 && visible.every((i) => selected.has(i.client_id));
  const selectedItems = items.filter((i) => selected.has(i.client_id));
  const control =
    "h-9 rounded-lg border border-border bg-background px-2.5 text-sm focus:outline-none focus:ring-2 focus:ring-primary/40";

  const multiPanel = (
    <div className="mt-5">
      <Panel
        title={`5+ branches: PDF statement only (${multibranch.length})`}
        description="PDF statement only by default. Text and call are locked: Accounting can unlock one client at a time as a special case (valid for this cycle only)."
      >
        <div className="overflow-x-auto">
          <table className="w-full min-w-[800px] text-sm">
            <thead>
              <tr className="border-b border-border text-left text-[11px] uppercase tracking-wider text-muted-foreground">
                <th className="px-3 py-2.5 font-semibold">Client</th>
                <th className="px-3 py-2.5 font-semibold">Contact</th>
                <th className="px-3 py-2.5 text-right font-semibold">Branches</th>
                <th className="px-3 py-2.5 text-right font-semibold">Overdue</th>
                <th className="px-3 py-2.5 text-right font-semibold">Total</th>
                <th className="px-3 py-2.5 font-semibold">Status</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-border">
              {multibranch.map((i) => (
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
                      <p className="text-xs text-muted-foreground">
                        {[i.ar_owner && `Account Owner: ${ownerName(i.ar_owner)}`]
                          .filter(Boolean)
                          .join(" · ")}
                      </p>
                      <ScheduleLine value={i.collection_schedule} />
                      <CreditLine terms={i.credit_terms} limit={i.credit_limit} />

                      <div className="mt-1">
                        <InvoiceToggle
                          count={i.invoices.length}
                          open={openMulti === i.client_id}
                          onToggle={() =>
                            setOpenMulti(openMulti === i.client_id ? null : i.client_id)
                          }
                        />
                      </div>
                      <SelectionLine
                        count={i.invoices.length}
                        unticked={untickedOf(i).size}
                        sent={sentAmount(i)}
                      />
                      <p className="mt-1 text-[10px] text-muted-foreground">
                        Data from Zoho: {when(i.refreshed_at)} ·{" "}
                        <StatementHistory
                          clientId={i.client_id}
                          fileId={i.pdf_file_id}
                          at={i.pdf_generated_at}
                        />
                      </p>
                      <p className="mt-1">
                        <StatementActions
                          clientId={i.client_id}
                          clientName={i.client_name}
                          excluded={[...untickedOf(i)]}
                          approved={i.approved}
                          getName={askName}
                        />
                      </p>
                    </td>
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
                    <td className="px-3 py-3">
                      {unlockedOf(i) ? (
                        <>
                          <span className="rounded-full bg-amber-100 px-2.5 py-0.5 text-[11px] font-semibold text-amber-900">
                            Text and call unlocked (special case)
                          </span>
                          <p className="mt-1.5 flex flex-wrap items-center gap-1.5">
                            {!(i.approved && i.allow_multibranch) ? (
                              <button
                                type="button"
                                disabled={busy}
                                onClick={() => void save([i], true)}
                                className="rounded-md bg-primary px-2 py-0.5 text-[11px] font-semibold text-primary-foreground"
                              >
                                Approve with text and call
                              </button>
                            ) : (
                              <span className="text-[11px] text-muted-foreground">
                                Approved this cycle by {i.approved_by || "Accounting"}
                              </span>
                            )}
                            <button
                              type="button"
                              disabled={busy}
                              onClick={() => {
                                setUnlockLocal((p) => ({ ...p, [i.client_id]: false }));
                                if (i.approved && i.allow_multibranch) void save([i], true);
                              }}
                              className="rounded-md border border-border px-2 py-0.5 text-[11px] font-semibold hover:bg-muted"
                            >
                              Lock again
                            </button>
                          </p>
                        </>
                      ) : (
                        <>
                          <span className="rounded-full bg-muted px-2.5 py-0.5 text-[11px] font-semibold">
                            PDF only
                          </span>
                          <p className="mt-1.5 flex flex-wrap items-center gap-1.5">
                            {(["Text", "Call"] as const).map((c) => (
                              <span
                                key={c}
                                title="Special case: locked until Accounting unlocks this client"
                                className="inline-flex items-center gap-1 rounded-md border border-border px-1.5 py-0.5 text-[10px] font-semibold text-muted-foreground opacity-70"
                              >
                                <Lock className="h-3 w-3" /> {c} locked
                              </span>
                            ))}
                            <button
                              type="button"
                              disabled={busy}
                              onClick={() => {
                                if (
                                  window.confirm(
                                    `Unlock text and call for ${i.client_name}?\n\nSpecial case: the account has ${i.branch_count} branches. After you approve it, the reminder engine may text and call this client this cycle. The unlock ends with the cycle.`,
                                  )
                                )
                                  setUnlockLocal((p) => ({ ...p, [i.client_id]: true }));
                              }}
                              className="rounded-md border border-primary px-2 py-0.5 text-[11px] font-semibold text-primary hover:bg-primary/10"
                            >
                              Unlock text and call
                            </button>
                          </p>
                        </>
                      )}
                    </td>
                  </tr>
                  {openMulti === i.client_id ? (
                    <tr>
                      <td colSpan={6} className="px-3 pb-4">
                        <InvoiceTable
                          invoices={i.invoices}
                          selectable={{
                            unticked: untickedOf(i),
                            onToggle: (n) => {
                              toggleInvoice(i, n);
                            },
                          }}
                          channels={channelsFor(i)}
                        />
                      </td>
                    </tr>
                  ) : null}
                </Fragment>
              ))}
              {multibranch.length === 0 ? (
                <tr>
                  <td colSpan={6} className="px-4 py-6 text-center text-sm text-muted-foreground">
                    None.
                  </td>
                </tr>
              ) : null}
            </tbody>
          </table>
        </div>
      </Panel>
    </div>
  );
  return (
    <AppShell
      title="Contact Approvals"
      subtitle="Accounting approves which clients may be texted and called this week (Mon to Sun) · each is contacted on its preferred day, otherwise Wednesday to Friday"
      actions={<RefreshButton isFetching={isFetching} onRefresh={() => refetch()} />}
    >
      {
        <>
          {weeklyAt ? (
            <div className="mb-4 flex flex-wrap items-center gap-x-4 gap-y-1 rounded-xl border border-border bg-card px-4 py-3 text-sm">
              <span>
                <span className="text-muted-foreground">Invoices from Zoho as of </span>
                <span className="font-semibold">
                  {new Date(weeklyAt).toLocaleString("en-PH", {
                    weekday: "short",
                    month: "short",
                    day: "numeric",
                    hour: "numeric",
                    minute: "2-digit",
                  })}
                </span>
              </span>
              <span>
                <span className="text-muted-foreground">This cycle: </span>
                <span className="font-semibold">
                  {cycleDay(cycleStartMs)} – {cycleDay(cycleStartMs + 6 * 86400000)}
                </span>
              </span>
              {refreshedSince ? (
                <span className="text-muted-foreground">
                  {refreshedSince} client(s) refreshed since (contacted, or on their collection day)
                </span>
              ) : null}
            </div>
          ) : null}
          <div className="grid gap-4 sm:grid-cols-3">
            <StatCard
              label="Pending approval"
              value={String(pending.length)}
              hint={peso(pending.reduce((t, i) => t + i.total, 0)) + " outstanding"}
              tone="primary"
              onClick={() => setStatus("PENDING")}
              active={status === "PENDING"}
            />
            <StatCard
              label="Approved to contact"
              value={String(approved.length)}
              hint={peso(approved.reduce((t, i) => t + i.total, 0)) + " outstanding"}
              onClick={() => setStatus("APPROVED")}
              active={status === "APPROVED"}
            />
            <StatCard
              label="All clients with unpaid invoices"
              value={String(items.length)}
              onClick={() => setStatus("ALL")}
              active={status === "ALL"}
            />
          </div>

          {accountFilter.bar && <div className="mt-5">{accountFilter.bar}</div>}
          <div className="surface-card mt-5 flex flex-wrap items-center gap-2.5 p-3">
            <input
              value={q}
              onChange={(e) => setQ(e.target.value)}
              placeholder="Search client, contact, phone, sales person…"
              className={`${control} min-w-[220px] flex-1`}
            />
            <select
              value={status}
              onChange={(e) => setStatus(e.target.value as typeof status)}
              className={control}
              aria-label="Status"
            >
              <option value="PENDING">Pending</option>
              <option value="APPROVED">Approved</option>
              <option value="ALL">All</option>
            </select>
            <label className="flex items-center gap-1.5 text-sm">
              <input
                type="checkbox"
                checked={overdueOnly}
                onChange={(e) => setOverdueOnly(e.target.checked)}
              />{" "}
              Overdue only
            </label>
            <button
              type="button"
              disabled={busy || !selectedItems.length}
              onClick={() => save(selectedItems, true)}
              className="h-9 rounded-lg bg-primary px-3 text-sm font-semibold text-primary-foreground disabled:opacity-40"
            >
              Approve selected ({selectedItems.length})
            </button>
            <button
              type="button"
              disabled={busy || !selectedItems.length}
              onClick={() => save(selectedItems, false)}
              className="h-9 rounded-lg border border-border px-3 text-sm font-semibold hover:bg-muted disabled:opacity-40"
            >
              Remove approval
            </button>
            <button
              type="button"
              disabled={busy || !selected.size}
              onClick={() => contactNow(items.filter((i) => selected.has(i.client_id)))}
              className="h-9 rounded-lg border border-primary px-3 text-sm font-semibold text-primary disabled:opacity-40"
            >
              Contact selected now
            </button>
            <button
              type="button"
              onClick={() =>
                downloadCsv(
                  "contact-approvals",
                  [
                    "Client",
                    "Parent",
                    "Contact",
                    "Phone",
                    "Email",
                    "Overdue",
                    "Current",
                    "Total",
                    "Invoices",
                    "Account owner",
                    "Approved",
                    "Approved by",
                    "Approved at",
                    "Note",
                  ],
                  visible.map((i) => [
                    i.client_name,
                    i.parent_name,
                    i.contact_person,
                    i.phone,
                    i.email,
                    i.overdue,
                    i.current,
                    i.total,
                    i.invoices.map((v) => v.number).join(" "),
                    ownerName(i.ar_owner),
                    i.approved ? "Yes" : "No",
                    i.approved_by,
                    i.approved_at,
                    i.approval_note,
                  ]),
                )
              }
              className="h-9 rounded-lg border border-border px-3 text-sm font-semibold hover:bg-muted"
            >
              Export CSV
            </button>
          </div>
          {msg ? <p className="mt-2 text-sm">{msg}</p> : null}

          <div className="mt-5">
            <div className="mb-3 flex gap-2">
              {(
                [
                  ["OVERDUE", `Overdue (${overdueCount})`],
                  ["CURRENT", `Current only (${currentOnlyCount})`],
                  ["MULTI", `5+ branches (PDF only) (${multibranch.length})`],
                ] as const
              ).map(([k, label]) => (
                <button
                  key={k}
                  type="button"
                  onClick={() => setKind(k)}
                  className={`rounded-full px-4 py-1.5 text-sm font-semibold ${kind === k ? "bg-primary text-primary-foreground" : "border border-border bg-card hover:bg-muted"}`}
                >
                  {label}
                </button>
              ))}
              {kind === "CURRENT" ? (
                <span className="self-center text-xs text-muted-foreground">
                  Clients with invoices not yet due: decide whether to contact them this cycle.
                </span>
              ) : null}
            </div>
            {kind === "MULTI" ? (
              multiPanel
            ) : (
              <Panel
                title="Clients"
                description={`${visible.length} shown · only approved clients are texted or called (by /call or the automation)`}
              >
                {isLoading ? <SkeletonRows /> : null}
                {error ? (
                  <p className="px-4 py-6 text-sm text-destructive">Could not load clients.</p>
                ) : null}
                <div className="overflow-x-auto">
                  <table className="w-full min-w-[1000px] text-sm">
                    <thead>
                      <tr className="border-b border-border text-left text-[11px] uppercase tracking-wider text-muted-foreground">
                        <th className="px-3 py-2.5">
                          <input
                            type="checkbox"
                            aria-label="Select all shown"
                            checked={allVisibleSelected}
                            onChange={() =>
                              setSelected(
                                allVisibleSelected
                                  ? new Set()
                                  : new Set(visible.map((i) => i.client_id)),
                              )
                            }
                          />
                        </th>
                        <th className="px-3 py-2.5 font-semibold">Client</th>
                        <th className="px-3 py-2.5 font-semibold">Contact</th>
                        <th className="px-3 py-2.5 text-right font-semibold">Overdue</th>
                        <th className="px-3 py-2.5 text-right font-semibold">Current</th>
                        <th className="px-3 py-2.5 text-right font-semibold">Total</th>
                        <th className="px-3 py-2.5 font-semibold">Approval</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-border">
                      {paged.map((i) => (
                        <Fragment key={i.client_id}>
                          <tr className={i.approved ? "" : "bg-warning/5"}>
                            <td className="px-3 py-3 align-top">
                              <input
                                type="checkbox"
                                aria-label={`Select ${i.client_name}`}
                                checked={selected.has(i.client_id)}
                                onChange={() => toggle(i.client_id)}
                              />
                            </td>
                            <td className="px-3 py-3 align-top">
                              <a
                                href={`/clients/${encodeURIComponent(i.client_id)}`}
                                className="font-semibold hover:underline"
                                onClick={(e) => e.stopPropagation()}
                              >
                                {i.client_name}
                              </a>
                              <p className="text-xs text-muted-foreground">
                                {[
                                  i.parent_name !== i.client_name ? i.parent_name : "",
                                  i.segment,
                                  i.ar_owner && `Account Owner: ${ownerName(i.ar_owner)}`,
                                ]
                                  .filter(Boolean)
                                  .join(" · ")}
                              </p>
                              <ScheduleLine value={i.collection_schedule} />
                              <CreditLine terms={i.credit_terms} limit={i.credit_limit} />
                              <div className="mt-1 flex flex-wrap gap-1">
                                {future(i.promise_until) ? (
                                  <span className="rounded-full bg-success/12 px-2 py-0.5 text-[10px] font-semibold text-success">
                                    Promise until {day(i.promise_until)}
                                  </span>
                                ) : null}
                                {future(i.ar_handoff_until) ? (
                                  <span className="rounded-full bg-warning/15 px-2 py-0.5 text-[10px] font-semibold text-warning">
                                    AR handling until {day(i.ar_handoff_until)}
                                  </span>
                                ) : null}
                                <button
                                  type="button"
                                  onClick={() => setOpen(open === i.client_id ? null : i.client_id)}
                                  className="rounded-full border border-border px-2 py-0.5 text-[10px] font-semibold hover:bg-muted"
                                >
                                  {open === i.client_id
                                    ? "Hide invoices"
                                    : `Show ${i.invoices.length} invoice(s)`}
                                </button>
                              </div>
                              <SelectionLine
                                count={i.invoices.length}
                                unticked={untickedOf(i).size}
                                sent={sentAmount(i)}
                              />
                              <p className="mt-1 text-[10px] text-muted-foreground">
                                Data from Zoho: {when(i.refreshed_at)} ·{" "}
                                <StatementHistory
                                  clientId={i.client_id}
                                  fileId={i.pdf_file_id}
                                  at={i.pdf_generated_at}
                                />
                              </p>
                              <p className="mt-1">
                                <StatementActions
                                  clientId={i.client_id}
                                  clientName={i.client_name}
                                  excluded={[...untickedOf(i)]}
                                  approved={i.approved}
                                  getName={askName}
                                />
                              </p>
                            </td>
                            <td className="px-3 py-3 align-top text-xs">
                              {i.client_id.endsWith("___NOCONTACT") ? (
                                <p className="mb-1">
                                  <a
                                    href="/contacts?tab=unreachable"
                                    title="No email and no phone in Zoho: a reminder cannot be delivered. Fix it in Contacts to Fix."
                                    className="rounded-full bg-destructive/15 px-2 py-0.5 text-[10px] font-bold uppercase tracking-wide text-destructive hover:underline"
                                  >
                                    No contact: cannot be reached
                                  </a>
                                </p>
                              ) : null}
                              <p className="font-semibold">
                                {i.contact_person || (
                                  <span className="text-destructive">No contact person</span>
                                )}
                              </p>
                              <p>{i.phone || <span className="text-destructive">No phone</span>}</p>
                              <p className="truncate">
                                {i.email || <span className="text-muted-foreground">No email</span>}
                              </p>
                            </td>
                            <td className="px-3 py-3 text-right align-top tabular-nums font-semibold text-destructive">
                              {i.overdue ? peso(i.overdue) : "–"}
                            </td>
                            <td className="px-3 py-3 text-right align-top tabular-nums">
                              {i.current ? peso(i.current) : "–"}
                            </td>
                            <td className="px-3 py-3 text-right align-top tabular-nums font-semibold">
                              {peso(i.total)}
                            </td>
                            <td className="px-3 py-3 align-top">
                              {i.approved ? (
                                <>
                                  <span className="rounded-full bg-success/12 px-2.5 py-0.5 text-[11px] font-semibold text-success">
                                    Approved
                                  </span>
                                  <p className="mt-1 text-[11px] text-muted-foreground">
                                    {i.approved_by} · {when(i.approved_at)}
                                  </p>
                                  <CycleStatus i={i} />
                                  <button
                                    type="button"
                                    disabled={busy}
                                    onClick={() => save([i], false)}
                                    className="mt-1 rounded-md border border-border px-2 py-0.5 text-xs font-semibold hover:bg-muted disabled:opacity-50"
                                  >
                                    Remove
                                  </button>
                                  {selectionChanged(i) ? (
                                    <button
                                      type="button"
                                      disabled={busy}
                                      onClick={() => save([i], true)}
                                      className="ml-1 mt-1 rounded-md bg-primary px-2 py-0.5 text-xs font-semibold text-primary-foreground disabled:opacity-50"
                                    >
                                      Save selection
                                    </button>
                                  ) : null}
                                </>
                              ) : (
                                <>
                                  <span className="rounded-full bg-warning/15 px-2.5 py-0.5 text-[11px] font-semibold text-warning">
                                    Pending
                                  </span>
                                  {i.approval_expired ? (
                                    <p className="mt-1 text-[11px] text-muted-foreground">
                                      Approved last cycle
                                      {i.approved_by ? ` by ${i.approved_by}` : ""}: approve again
                                      for this cycle
                                    </p>
                                  ) : null}
                                  <CycleStatus i={i} />
                                  {i.approval_note ? (
                                    <p className="mt-1 text-[11px] text-muted-foreground">
                                      Note: {i.approval_note}
                                    </p>
                                  ) : null}
                                  <button
                                    type="button"
                                    disabled={busy}
                                    onClick={() => save([i], true)}
                                    className="mt-1 block rounded-md bg-primary px-2 py-0.5 text-xs font-semibold text-primary-foreground disabled:opacity-50"
                                  >
                                    Approve
                                  </button>
                                </>
                              )}
                            </td>
                          </tr>
                          {open === i.client_id ? (
                            <tr>
                              <td />
                              <td colSpan={6} className="px-3 pb-4">
                                <InvoiceTable
                                  invoices={i.invoices}
                                  selectable={{
                                    unticked: untickedOf(i),
                                    onToggle: (n) => {
                                      toggleInvoice(i, n);
                                    },
                                  }}
                                  channels={channelsFor(i)}
                                />
                              </td>
                            </tr>
                          ) : null}
                        </Fragment>
                      ))}
                      {!isLoading && visible.length === 0 ? (
                        <tr>
                          <td
                            colSpan={7}
                            className="px-4 py-8 text-center text-sm text-muted-foreground"
                          >
                            Nothing here.
                          </td>
                        </tr>
                      ) : null}
                    </tbody>
                  </table>
                </div>
                <Pager
                  total={visible.length}
                  page={page}
                  pageSize={pageSize}
                  onPage={setPage}
                  onPageSize={setPageSize}
                />
              </Panel>
            )}
          </div>
        </>
      }
    </AppShell>
  );
}

/** What has happened with this client in the current cycle (texts and calls via /call or the automation). */
function CycleStatus({ i }: { i: Item }) {
  const t = (v: string) =>
    v
      ? new Date(v).toLocaleString("en-PH", {
          month: "short",
          day: "numeric",
          hour: "numeric",
          minute: "2-digit",
        })
      : "";
  const ch = (c: string) =>
    c === "SMS" ? "SMS" : c === "VIBER" ? "Viber" : c === "WHATSAPP" ? "WhatsApp" : "Email";
  const tone: Record<string, string> = {
    Answered: "text-success",
    "Retry pending": "text-warning",
    "In progress": "text-warning",
    "Not reached": "text-destructive",
    "No answer": "text-destructive",
  };
  if (!i.text_this_cycle && !i.call_this_cycle)
    return <p className="mt-1 text-[11px] text-muted-foreground">Not contacted yet this cycle</p>;
  return (
    <div className="mt-1 space-y-0.5 text-[11px]">
      {i.text_this_cycle ? (
        <p>
          <span className="font-semibold">Text sent</span> · {ch(i.last_text_channel)} ·{" "}
          {t(i.last_text_at)}
          <span className="text-muted-foreground"> · {i.last_text_source}</span>
        </p>
      ) : (
        <p className="text-muted-foreground">No text this cycle</p>
      )}
      {i.call_this_cycle ? (
        <p>
          <span className="font-semibold">Called</span> · {t(i.last_call_at)}{" "}
          <span className={`font-semibold ${tone[i.last_call_result] ?? ""}`}>
            {i.last_call_result}
          </span>
          {i.next_retry_at ? (
            <span className="text-muted-foreground">
              {" "}
              · next attempt {nextAttemptLabel(i.next_retry_at)}
            </span>
          ) : null}
          <span className="text-muted-foreground"> · {i.last_call_source}</span>
        </p>
      ) : (
        <p className="text-muted-foreground">Not called this cycle</p>
      )}
    </div>
  );
}

/** "4 of 6 invoices · PHP X sent": shown when some invoices are unticked. */
function SelectionLine({
  count,
  unticked,
  sent,
}: {
  count: number;
  unticked: number;
  sent: number;
}) {
  if (!unticked) return null;
  return (
    <p className="mt-1 text-[11px] font-semibold text-primary">
      {count - unticked} of {count} invoices selected · PHP{" "}
      {sent.toLocaleString("en-PH", { minimumFractionDigits: 2, maximumFractionDigits: 2 })} sent
    </p>
  );
}
