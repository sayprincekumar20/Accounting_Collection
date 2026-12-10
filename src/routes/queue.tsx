import { agentState, amountOnce, isInQueue } from "@/lib/queue-waiting";
import { useEffect, useMemo, useState } from "react";
import { Pager } from "@/components/collections/Pager";
import { createFileRoute } from "@tanstack/react-router";
import { SkeletonRows } from "@/components/collections/Skeleton";
import { useQuery } from "@tanstack/react-query";
import { useAccountFilter } from "@/components/collections/AccountFilters";
import { downloadCsv } from "@/lib/csv";
import { AppShell } from "@/components/AppShell";
import {
  LogFilterBar,
  matchesLogFilters,
  sourceLabel,
  useLogFilters,
} from "@/components/collections/LogFilters";
import {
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
      { title: "Reminder Queue | Rare Global Food Collections" },
      {
        name: "description",
        content:
          "Pending, sent and failed overdue reminders with preferred channel and fallback channel per client, synced live from n8n.",
      },
      { property: "og:title", content: "Reminder Queue | Rare Global Food Collections" },
    ],
  }),
  component: QueuePage,
});

interface QueueRow {
  queue_id: string;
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

const QUEUE_STATUSES = [
  { value: "all", label: "Approved, in queue (default)" },
  { value: "q_ALL", label: "Everything this cycle except not approved" },
  { value: "q_NOTYET", label: "Agent has not tried yet" },
  { value: "q_WAITING_SCHEDULE", label: "Waiting for its planned day" },
  { value: "q_PENDING", label: "Pending" },
  { value: "q_WAITING_QUOTA", label: "Waiting on quota" },
  { value: "q_SENT", label: "Sent" },
  { value: "q_FAILED", label: "Failed" },
  { value: "q_HELD", label: "Held (paused)" },
  { value: "q_SUPPRESSED", label: "Suppressed (promise / AR)" },
  { value: "q_SKIPPED_MULTIBRANCH", label: "Skipped: 5+ branches" },
  { value: "q_SKIPPED_SALESPERSON", label: "Skipped: sales person" },
  { value: "q_SKIPPED_NOT_SALES_TEAM", label: "Skipped: owner not in Sales Team" },
  { value: "q_PAID", label: "Paid before sending" },
  { value: "q_STALE", label: "Stale (retired)" },
  { value: "q_EARLIER", label: "Earlier cycles (not this week)" },
];

function peso(v: number) {
  return "PHP " + Number(v || 0).toLocaleString("en-PH", { minimumFractionDigits: 2 });
}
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

function useQueue() {
  return useQuery({
    queryKey: ["reminder-queue-list"],
    queryFn: async () => {
      const r = await fetch("/api/reminder-queue-list");
      if (!r.ok) throw new Error("Queue fetch failed");
      const d = await r.json();
      return (d.queue ?? []) as QueueRow[];
    },
    refetchInterval: 14400000, // 4 hours -- see hard-refresh button for on-demand updates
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
  // Rows of earlier cycles (old SENT rows, clients that no longer exist) used to be counted as "this cycle"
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
  const statusIsMine = QUEUE_STATUSES.some((o) => o.value === filters.status);
  const wanted = statusIsMine && filters.status !== "all" ? filters.status.slice(2) : "";
  // Default view: the approved clients of this cycle. Other statuses are reached through the cards / status filter.
  const notApproved = (q: QueueRow) => q.queue_status.toUpperCase() === "WAITING_APPROVAL";
  const visible = (
    wanted === "STALE" ? all : wanted === "EARLIER" ? earlier : queue.filter((q) => !notApproved(q))
  ).filter(
    (q) =>
      (wanted === ""
        ? isInQueue(q.queue_status)
        : wanted === "EARLIER" || wanted === "ALL"
          ? true
          : wanted === "NOTYET"
            ? isInQueue(q.queue_status) && agentState(q).progress === "not_yet"
            : q.queue_status.toUpperCase() === wanted) &&
      matchesLogFilters(
        {
          name: q.client_name,
          contact: q.contact_person,
          extra: `${q.invoice_numbers} ${q.preferred_channel} ${q.client_id}`,
          lastActivity: q.sent_date || q.attempted_date || q.created_date,
          source: q.trigger_source,
        },
        { ...filters, status: "all" },
      ),
  );
  const [page, setPage] = useState(0);
  const [pageSize, setPageSize] = useState(50);
  const pageCount = Math.max(1, Math.ceil(visible.length / pageSize));
  const safePage = Math.min(page, pageCount - 1);
  const paged = visible.slice(safePage * pageSize, (safePage + 1) * pageSize);
  useEffect(() => {
    setPage(0);
  }, [visible.length, pageSize]);
  const toggle = (st: string) => setFilters({ status: filters.status === st ? "all" : st });

  return (
    <AppShell
      title="Reminder Queue"
      subtitle="Built by the reminder engine · live"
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
          label="Approved, in queue"
          value={String(approved.length)}
          hint={peso(amountOnce(approved))}
          tone="primary"
          onClick={() => setFilters({ status: "all" })}
          active={filters.status === "all"}
        />
        <StatCard
          label="Agent has not tried yet"
          value={String(notYet.length)}
          hint={peso(amountOnce(notYet))}
          onClick={() => toggle("q_NOTYET")}
          active={filters.status === "q_NOTYET"}
        />
        <StatCard
          label="Agent tried: sent"
          value={String(sent.length)}
          onClick={() => toggle("q_SENT")}
          active={filters.status === "q_SENT"}
        />
        <StatCard
          label="Tried, failed"
          value={String(triedOnly.length)}
          hint="needs a retry"
          onClick={() => toggle("q_FAILED")}
          active={filters.status === "q_FAILED"}
        />
        <StatCard
          label="Waiting on quota"
          value={String(waiting.length)}
          hint={peso(amountOnce(waiting))}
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
          shown={visible.length}
          total={wanted === "" ? approved.length : queue.length}
          statusOptions={QUEUE_STATUSES}
          rangeLabel="Any activity date"
          searchPlaceholder="Search client, contact, invoice, channel…"
        />
      </div>

      <div className="mt-5">
        <ContactPlan />
      </div>

      <div className="mt-5">
        <Panel title="Queue entries">
          {isLoading ? <SkeletonRows /> : null}
          {error ? <p className="p-4 text-sm text-destructive">Could not load the queue.</p> : null}
          <div className="overflow-x-auto">
            <table className="w-full min-w-[920px] text-sm">
              <thead>
                <tr className="border-b border-border text-left text-[11px] uppercase tracking-wider text-muted-foreground">
                  <th className="px-4 py-2.5 font-semibold">Client</th>
                  <th className="px-4 py-2.5 font-semibold">Preferred</th>
                  <th className="px-4 py-2.5 font-semibold">Fallback</th>
                  <th className="px-4 py-2.5 text-right font-semibold">Amount</th>
                  <th className="px-4 py-2.5 font-semibold">Due</th>
                  <th className="px-4 py-2.5 font-semibold">Planned day</th>
                  <th className="px-4 py-2.5 font-semibold">Agent</th>
                  <th className="px-4 py-2.5 font-semibold">Sent</th>
                  <th className="px-4 py-2.5 font-semibold">Status</th>
                  <th className="px-4 py-2.5 font-semibold">Source</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-border">
                {paged.map((q) => (
                  <tr key={q.queue_id} className="hover:bg-muted/60">
                    <td className="px-4 py-3 font-semibold">{q.client_name}</td>
                    <td className="px-4 py-3">
                      {!q.preferred_channel ? (
                        <span className="text-xs text-muted-foreground">None available</span>
                      ) : (
                        <ChannelBadge channel={q.preferred_channel.toLowerCase()} />
                      )}
                    </td>
                    <td className="px-4 py-3">
                      {q.fallback_channel ? (
                        <ChannelBadge channel={q.fallback_channel.toLowerCase()} />
                      ) : (
                        <span className="text-xs text-muted-foreground">—</span>
                      )}
                    </td>
                    <td className="px-4 py-3 text-right tabular-nums">
                      {peso(q.collection_amount)}
                    </td>
                    <td className="px-4 py-3">{shortDate(q.due_date)}</td>
                    <td className="px-4 py-3 text-xs">
                      {(() => {
                        const p = plannedDayLabel(q.planned_day ?? "", q.planned_by ?? "");
                        return p.day ? (
                          <>
                            <span className="font-semibold">{p.day}</span>
                            <span className="block text-muted-foreground">{p.why}</span>
                          </>
                        ) : (
                          <span className="text-muted-foreground">—</span>
                        );
                      })()}
                    </td>
                    <td className="px-4 py-3 text-xs">
                      <span className="font-semibold">{agentState(q).label}</span>
                      {agentState(q).note ? (
                        <span className="block text-muted-foreground">{agentState(q).note}</span>
                      ) : null}
                    </td>
                    <td className="px-4 py-3 text-xs text-muted-foreground">
                      {q.sent_date ? shortDate(q.sent_date) : "—"}
                    </td>
                    <td className="px-4 py-3">
                      <StatusPill status={q.queue_status.toLowerCase()} />
                    </td>
                    <td className="px-4 py-3 text-xs font-semibold">
                      {q.trigger_source ? sourceLabel(q.trigger_source, q.requested_by) : "—"}
                    </td>
                  </tr>
                ))}
                {!isLoading && visible.length === 0 ? (
                  <tr>
                    <td
                      colSpan={10}
                      className="px-4 py-8 text-center text-sm text-muted-foreground"
                    >
                      No queue entries match.
                    </td>
                  </tr>
                ) : null}
              </tbody>
            </table>
          </div>
          <Pager
            total={visible.length}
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
