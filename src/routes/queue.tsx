import {
  agentState,
  amountOnce,
  byClient,
  isInQueue,
  matchesQueueFilter,
  QUEUE_FILTERS,
} from "@/lib/queue-waiting";
import { useEffect, useMemo, useState } from "react";
import { Pager } from "@/components/collections/Pager";
import { createFileRoute } from "@tanstack/react-router";
import { SkeletonRows } from "@/components/collections/Skeleton";
import { useQuery } from "@tanstack/react-query";
import { useAccountFilter } from "@/components/collections/AccountFilters";
import { downloadCsv } from "@/lib/csv";
import { AppShell } from "@/components/AppShell";
import { LogFilterBar } from "@/components/collections/LogFilters";
import { matchesLogFilters, sourceLabel, useLogFilters } from "@/lib/log-filters";
import { peso } from "@/lib/collections";
import {
  AmountInfo,
  Panel,
  ChannelBadge,
  StatusPill,
  StatCard,
  RefreshButton,
} from "@/components/collections/Bits";
import { cycleStart } from "@/lib/cycle";
import { plannedDayLabel } from "@/lib/planned-day";
import { ContactPlan } from "@/components/collections/ContactPlan";

export const Route = createFileRoute("/queue")({
  head: () => ({
    meta: [
      { title: "Reminder Queue | Rare Global Food Finance Hub" },
      {
        name: "description",
        content:
          "Pending, sent and failed overdue reminders with preferred channel and fallback channel per client, from the reminder engine.",
      },
      { property: "og:title", content: "Reminder Queue | Rare Global Food Finance Hub" },
    ],
  }),
  component: QueuePage,
});

interface QueueRow {
  queue_id: string;
  kind?: string;
  client_id: string;
  client_name: string;
  contact_person: string;
  preferred_channel: string;
  queue_status: string;
  fallback_channel: string;
  fallback_status: string;
  collection_amount: number;
  due_date: string;
  invoice_numbers: string;
  created_date: string;
  attempted_date: string;
  sent_date: string;
  trigger_source?: string;
  requested_by?: string;
  collection_schedule?: string;
  planned_day?: string;
  planned_by?: string;
}

const QUEUE_STATUSES = QUEUE_FILTERS.map((f) => ({ value: f.value, label: f.label }));

function shortDate(v: string | null | undefined) {
  if (!v) return "—";
  try {
    return new Date(v).toLocaleDateString("en-PH", {
      month: "short",
      day: "numeric",
      year: "numeric",
    });
  } catch {
    return v;
  }
}

/** One channel of a client's line: the channel, what the agent did with it, and the engine status. */
function ChannelCell({ row, empty }: { row: QueueRow | undefined; empty: string }) {
  if (!row) return <span className="text-xs text-muted-foreground">{empty}</span>;
  const a = agentState(row);
  return (
    <div className="text-xs">
      {row.preferred_channel ? (
        <ChannelBadge channel={row.preferred_channel.toLowerCase()} />
      ) : (
        <span className="text-muted-foreground">None available</span>
      )}
      <span className="mt-1 block font-semibold">{a.label}</span>
      {a.note ? <span className="block text-muted-foreground">{a.note}</span> : null}
      <span className="mt-1 inline-block">
        <StatusPill status={row.queue_status.toLowerCase()} />
      </span>
    </div>
  );
}

function fallbackNote(status: string) {
  const s = String(status ?? "").toUpperCase();
  if (s === "STANDBY" || !s) return "used only if the text fails";
  if (s === "SENT" || s === "DELIVERED") return "used instead: sent";
  if (s === "FAILED") return "used instead: failed too";
  return "now in use";
}

function useQueue() {
  return useQuery({
    queryKey: ["reminder-queue-list"],
    queryFn: async () => {
      const r = await fetch("/api/reminder-queue-list");
      if (!r.ok) throw new Error("Queue fetch failed");
      const d = await r.json();
      return (d.queue ?? []) as QueueRow[];
    },
    // Approvals enter the queue at once: fresh when the page opens, and every minute for approvals by a colleague.
    refetchOnMount: "always",
    refetchInterval: 60_000,
  });
}

function QueuePage() {
  const { data, isLoading, isFetching, error, refetch } = useQueue();
  const accountFilter = useAccountFilter(
    (data ?? []).map((q) => ({
      client_id: q.client_id,
      client_name: q.client_name,
      parent_name: "",
    })),
  );
  const allowByAccount = accountFilter.allow;
  const all = useMemo(
    () => (data ?? []).filter((q) => allowByAccount(q.client_id)),
    [data, allowByAccount],
  );
  // Live queue = THIS week's rows (created, attempted or sent since Monday 00:00 Manila), not retired.
  // Rows of earlier cycles (old SENT rows, clients that no longer exist) used to be counted as "this week"
  // (Nov 26: 204 shown, 177 real); they stay available through the "Earlier cycles" filter, Stale likewise.
  const cycleMs = cycleStart().getTime();
  const inCycle = (q: QueueRow) =>
    [q.created_date, q.attempted_date, q.sent_date].some((d) =>
      d ? new Date(d).getTime() >= cycleMs : false,
    );
  const queue = all.filter((q) => q.queue_status.toUpperCase() !== "STALE" && inCycle(q));
  const earlier = all.filter((q) => q.queue_status.toUpperCase() !== "STALE" && !inCycle(q));
  // Only clients Accounting approved on the Approve page are in the queue; not-approved ones stay on Approve.
  const approved = queue.filter((q) => isInQueue(q.queue_status));
  const sent = approved.filter((q) => agentState(q).progress === "sent");
  const notYet = approved.filter((q) => agentState(q).progress === "not_yet");
  const triedOnly = approved.filter((q) => agentState(q).progress === "failed");
  const waiting = approved.filter((q) => q.queue_status.toUpperCase() === "WAITING_QUOTA");
  const [filters, setFilters, clearFilters] = useLogFilters("queue");
  // The cards also filter by "q_NOTYET", which is not a dropdown choice.
  const wanted = filters.status.startsWith("q_") ? filters.status : "all";
  const visible = (wanted === "q_EARLIER" ? earlier : queue).filter(
    (q) =>
      (wanted === "q_EARLIER"
        ? q.queue_status.toUpperCase() !== "WAITING_APPROVAL"
        : wanted === "q_NOTYET"
          ? isInQueue(q.queue_status) && agentState(q).progress === "not_yet"
          : matchesQueueFilter(wanted, q.queue_status)) &&
      matchesLogFilters(
        {
          name: q.client_name,
          contact: q.contact_person,
          extra: `${q.invoice_numbers} ${q.preferred_channel} ${q.client_id}`,
          lastActivity: q.sent_date || q.attempted_date || q.created_date,
          source: q.trigger_source,
        },
        { ...filters, status: "all", range: "all" }, // no period here: a saved one must not hide rows
      ),
  );
  const [page, setPage] = useState(0);
  const [pageSize, setPageSize] = useState(50);
  // One line per client: its text row and its call row side by side. Counts are clients, not rows.
  const entries = byClient(visible);
  const clients = (rows: QueueRow[]) => new Set(rows.map((q) => q.client_id)).size;
  const pageCount = Math.max(1, Math.ceil(entries.length / pageSize));
  const safePage = Math.min(page, pageCount - 1);
  const paged = entries.slice(safePage * pageSize, (safePage + 1) * pageSize);
  useEffect(() => {
    setPage(0);
  }, [entries.length, pageSize]);
  const toggle = (st: string) => setFilters({ status: filters.status === st ? "all" : st });

  return (
    <AppShell
      title="Reminders"
      subtitle="Queue: who is texted and called this week, and what happened"
      actions={
        <div className="flex items-center gap-2">
          <button
            type="button"
            onClick={() =>
              downloadCsv(
                "reminder-queue",
                [
                  "Client",
                  "Contact",
                  "Channel",
                  "Amount",
                  "Due",
                  "Status",
                  "Created",
                  "Sent",
                  "Source",
                  "Requested by",
                  "Invoices",
                ],
                visible.map((q) => [
                  q.client_name,
                  q.contact_person,
                  q.preferred_channel,
                  q.collection_amount,
                  q.due_date,
                  q.queue_status,
                  q.created_date,
                  q.sent_date,
                  q.trigger_source ?? "",
                  q.requested_by ?? "",
                  q.invoice_numbers,
                ]),
              )
            }
            className="h-9 rounded-lg border border-border px-3 text-sm font-semibold hover:bg-muted"
          >
            Export CSV
          </button>
          <RefreshButton isFetching={isFetching} onRefresh={() => refetch()} />
        </div>
      }
    >
      <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-5">
        <StatCard
          label="In queue this week"
          info="approved"
          value={String(clients(approved))}
          hint={`${peso(amountOnce(approved))} approved amount`}
          tone="primary"
          onClick={() => setFilters({ status: "all" })}
          active={filters.status === "all"}
        />
        <StatCard
          label="Not tried yet"
          info="waiting"
          value={String(clients(notYet))}
          hint={`${peso(amountOnce(notYet))} approved amount`}
          onClick={() => toggle("q_NOTYET")}
          active={filters.status === "q_NOTYET"}
        />
        <StatCard
          label="Sent or answered"
          value={String(clients(sent))}
          onClick={() => toggle("q_SENT")}
          active={filters.status === "q_SENT"}
        />
        <StatCard
          label="Failed"
          value={String(clients(triedOnly))}
          hint="needs a retry"
          onClick={() => toggle("q_FAILED")}
          active={filters.status === "q_FAILED"}
        />
        <StatCard
          label="Waiting: daily limit"
          value={String(clients(waiting))}
          hint={`${peso(amountOnce(waiting))} approved amount`}
          onClick={() => toggle("q_WAITING_QUOTA")}
          active={filters.status === "q_WAITING_QUOTA"}
        />
      </div>

      <div className="mt-5">
        {accountFilter.bar && <div className="mb-5">{accountFilter.bar}</div>}
        <LogFilterBar
          filters={filters}
          onChange={setFilters}
          onClear={clearFilters}
          shown={entries.length}
          total={wanted === "all" ? clients(approved) : clients(queue)}
          statusOptions={QUEUE_STATUSES}
          hideRange // the queue holds this week only; earlier weeks are a status choice
          hideUntagged
          searchPlaceholder="Search client, contact, invoice, channel…"
        />
      </div>

      <div className="mt-5">
        <ContactPlan />
      </div>

      <div className="mt-5">
        <Panel title="Clients in the queue">
          {isLoading ? <SkeletonRows /> : null}
          {error ? <p className="p-4 text-sm text-destructive">Could not load the queue.</p> : null}
          <div className="overflow-x-auto">
            <table className="w-full min-w-[920px] text-sm">
              <thead>
                <tr className="border-b border-border text-left text-[11px] uppercase tracking-wider text-muted-foreground">
                  <th className="px-4 py-2.5 font-semibold">Client</th>
                  <th className="px-4 py-2.5 font-semibold">Text message</th>
                  <th className="px-4 py-2.5 font-semibold">Fallback</th>
                  <th className="px-4 py-2.5 font-semibold">Call</th>
                  <th className="px-4 py-2.5 text-right font-semibold">
                    Approved amount{" "}
                    <span className="normal-case">
                      <AmountInfo kind="approved" align="right" />
                    </span>
                  </th>
                  <th className="px-4 py-2.5 font-semibold">Due</th>
                  <th className="px-4 py-2.5 font-semibold">Planned day</th>
                  <th className="px-4 py-2.5 font-semibold">Last sent</th>
                  <th className="px-4 py-2.5 font-semibold">Source</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-border">
                {paged.map((c) => {
                  const q = (c.text ?? c.call)!;
                  const p = plannedDayLabel(q.planned_day ?? "", q.planned_by ?? "");
                  return (
                    <tr key={c.rows.map((r) => r.queue_id).join("-")} className="hover:bg-muted/60">
                      <td className="px-4 py-3">
                        <span className="font-semibold">{q.client_name}</span>
                        {q.contact_person ? (
                          <span className="block text-xs text-muted-foreground">
                            {q.contact_person}
                          </span>
                        ) : null}
                      </td>
                      <td className="px-4 py-3">
                        <ChannelCell row={c.text} empty="No text channel" />
                      </td>
                      <td className="px-4 py-3">
                        {c.text?.fallback_channel ? (
                          <>
                            <ChannelBadge channel={c.text.fallback_channel.toLowerCase()} />
                            <span className="mt-1 block text-xs text-muted-foreground">
                              {fallbackNote(c.text.fallback_status)}
                            </span>
                          </>
                        ) : (
                          <span className="text-xs text-muted-foreground">—</span>
                        )}
                      </td>
                      <td className="px-4 py-3">
                        <ChannelCell row={c.call} empty="No call" />
                      </td>
                      <td className="px-4 py-3 text-right tabular-nums">
                        {peso(q.collection_amount)}
                      </td>
                      <td className="px-4 py-3">{shortDate(q.due_date)}</td>
                      <td className="px-4 py-3 text-xs">
                        {p.day ? (
                          <>
                            <span className="font-semibold">{p.day}</span>
                            <span className="block text-muted-foreground">{p.why}</span>
                          </>
                        ) : (
                          <span className="text-muted-foreground">—</span>
                        )}
                      </td>
                      <td className="px-4 py-3 text-xs text-muted-foreground">
                        {c.sentDate ? shortDate(c.sentDate) : "—"}
                      </td>
                      <td className="px-4 py-3 text-xs font-semibold">
                        {q.trigger_source ? sourceLabel(q.trigger_source, q.requested_by) : "—"}
                      </td>
                    </tr>
                  );
                })}
                {!isLoading && entries.length === 0 ? (
                  <tr>
                    <td colSpan={9} className="px-4 py-8 text-center text-sm text-muted-foreground">
                      No client matches.
                    </td>
                  </tr>
                ) : null}
              </tbody>
            </table>
          </div>
          <Pager
            total={entries.length}
            page={safePage}
            pageSize={pageSize}
            onPage={setPage}
            onPageSize={setPageSize}
          />
        </Panel>
      </div>
    </AppShell>
  );
}
