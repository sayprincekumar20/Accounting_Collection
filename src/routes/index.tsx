import { queueBreakdown } from "@/lib/overview-calc";
import { createFileRoute, Link } from "@tanstack/react-router";
import { SkeletonCards } from "@/components/collections/Skeleton";
import { useQuery } from "@tanstack/react-query";
import { useAccountFilter } from "@/components/collections/AccountFilters";
import { useMemo, useRef } from "react";
import { LogFilterBar } from "@/components/collections/LogFilters";
import { matchesLogFilters, useLogFilters } from "@/lib/log-filters";
import { AppShell } from "@/components/AppShell";
import { ArInsights } from "@/components/collections/ArInsights";
import {
  StatCard,
  Panel,
  ChannelBadge,
  StatusPill,
  RefreshButton,
} from "@/components/collections/Bits";

export const Route = createFileRoute("/")({
  head: () => ({
    meta: [
      { title: "Collections Overview | Rare Global Food Communications Hub" },
      {
        name: "description",
        content:
          "Live overdue-reminder overview across SMS, Email and Voice for Rare Global Food accounts receivable.",
      },
      { property: "og:title", content: "Collections Overview | Rare Global Food" },
    ],
  }),
  component: Overview,
});

const CHANNELS = [
  { id: "whatsapp", label: "WhatsApp", colorVar: "#25D366" },
  { id: "viber", label: "Viber", colorVar: "#7360F2" },
  { id: "sms", label: "SMS", colorVar: "#0EA5E9" },
  { id: "email", label: "Email", colorVar: "#F59E0B" },
  { id: "voice", label: "Voice", colorVar: "#EF4444" },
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
function timeAgo(v: string) {
  const diff = Date.now() - new Date(v).getTime();
  const mins = Math.floor(diff / 60000);
  if (mins < 60) return `${mins}m ago`;
  const hrs = Math.floor(mins / 60);
  if (hrs < 24) return `${hrs}h ago`;
  return `${Math.floor(hrs / 24)}d ago`;
}

function reasonLabel(reason: string) {
  const map: Record<string, string> = {
    payment_promise: "Promise to Pay",
    investigation_hold: "Investigation Hold",
    client_unavailable: "Client Unavailable",
    business_closed_pending_review: "Business Closed (Pending Review)",
  };
  return map[reason] ?? reason;
}

// Fast core data (n8n tables): shown as soon as it arrives.
function useOverviewData() {
  const freshRequest = useRef(false);
  const query = useQuery({
    queryKey: ["overview-core"],
    queryFn: async () => {
      const suffix = freshRequest.current ? "?fresh=1" : "";
      try {
        const [clientsRes, queueRes, countersRes, runsRes, promisesRes] = await Promise.all([
          fetch("/api/clients-list").then((r) => r.json()),
          fetch(`/api/reminder-queue-list${suffix}`).then((r) => r.json()),
          fetch(`/api/channel-counters${suffix}`).then((r) => r.json()),
          fetch("/api/daily-run-logs").then((r) => r.json()),
          fetch("/api/promise-history").then((r) => r.json()),
        ]);
        return {
          clients: clientsRes.clients || [],
          queue: queueRes.queue || [],
          counters: countersRes.counters || [],
          latestRun: (runsRes.runs || [])[0],
          promises: promisesRes.promises || [],
        };
      } finally {
        freshRequest.current = false;
      }
    },
    refetchInterval: 14400000, // 4 hours -- see hard-refresh button for on-demand updates
  });
  return {
    ...query,
    refetchFresh: () => {
      freshRequest.current = true;
      return query.refetch();
    },
  };
}

interface RecentItem {
  channel: string;
  client_name: string;
  preview: string;
  direction: string;
  occurred_at: string;
  status: string;
}

// Slower outside services (Telerivet SMS, Vapi calls, Gmail): loaded separately so they never
// hold up the page; a source that fails is simply left out.
function useRecentActivity() {
  return useQuery({
    queryKey: ["overview-recent"],
    queryFn: async () => {
      // eslint-disable-next-line @typescript-eslint/no-explicit-any
      type AnyJson = Record<string, any>;
      const get = (u: string): Promise<AnyJson> =>
        fetch(u)
          .then((r) => (r.ok ? r.json() : {}))
          .catch(() => ({}));
      const [smsRes, voiceRes, gmailRes, waRes, viberRes] = await Promise.all([
        get("/api/sms-conversations"),
        get("/api/vapi-calls-list"),
        get("/api/gmail-threads-list"),
        get("/api/whatsapp-conversations"),
        get("/api/viber-conversations"),
      ]);
      const recent: RecentItem[] = [];
      for (const c of smsRes["conversations"] || []) {
        const last = c.messages[c.messages.length - 1];
        if (last) {
          recent.push({
            channel: "sms",
            client_name: c.client_name,
            preview: last.content,
            // Only a message FROM the client is inbound (AI and AR replies are outbound).
            direction: last.role === "client" ? "inbound" : "outbound",
            occurred_at: last.ts,
            status: last.status || "",
          });
        }
      }
      for (const c of viberRes["conversations"] || []) {
        const last = c.messages?.[c.messages.length - 1];
        if (last) {
          recent.push({
            channel: "viber",
            client_name: c.client_name,
            preview: last.content,
            direction: last.role === "client" ? "inbound" : "outbound",
            occurred_at: last.ts || c.lastMessageAt,
            status: last.status || "",
          });
        }
      }
      for (const c of waRes["conversations"] || []) {
        const last = c.messages?.[c.messages.length - 1];
        if (last) {
          recent.push({
            channel: "whatsapp",
            client_name: c.client_name,
            preview: last.content,
            direction: last.role === "client" ? "inbound" : "outbound",
            occurred_at: last.ts || c.lastMessageAt,
            status: last.status || "",
          });
        }
      }
      for (const c of voiceRes["calls"] || []) {
        recent.push({
          channel: "voice",
          client_name: c.client_name,
          preview: c.preview || c.endedReason || c.status,
          direction: "outbound",
          occurred_at: c.startedAt,
          status: c.status,
        });
      }
      for (const t of gmailRes["threads"] || []) {
        recent.push({
          channel: "email",
          client_name: t.client_name,
          preview: t.lastMessagePreview,
          direction: t.lastDirection,
          occurred_at: t.lastMessageAt,
          status: "",
        });
      }
      recent.sort((a, b) => new Date(b.occurred_at).getTime() - new Date(a.occurred_at).getTime());
      return recent;
    },
    refetchInterval: 14400000,
  });
}

function Overview() {
  const { data, isLoading, isFetching, error, refetchFresh } = useOverviewData();
  const recentQ = useRecentActivity();
  const accountFilter = useAccountFilter(
    (data?.clients ?? []).map(
      (c: { client_id: string; client_name: string; parent_name?: string }) => ({
        client_id: c.client_id,
        client_name: c.client_name,
        parent_name: c.parent_name ?? "",
      }),
    ),
  );
  const allowByAccount = accountFilter.allow;
  const clients = useMemo(
    () => (data?.clients ?? []).filter((c: { client_id: string }) => allowByAccount(c.client_id)),
    [data, allowByAccount],
  );
  const queue = useMemo(
    () => (data?.queue ?? []).filter((q: { client_id: string }) => allowByAccount(q.client_id)),
    [data, allowByAccount],
  );
  const counters = data?.counters ?? [];
  const latestRun = data?.latestRun;
  // Shared filters (search, channel, period) narrow every card and list on this page.
  const [filters, setFilters, clearFilters] = useLogFilters("overview");
  const OVERVIEW_CHANNELS = [
    { value: "all", label: "All channels" },
    { value: "ch_email", label: "Email" },
    { value: "ch_sms", label: "SMS" },
    { value: "ch_viber", label: "Viber" },
    { value: "ch_whatsapp", label: "WhatsApp" },
    { value: "ch_voice", label: "Voice" },
  ];
  const channelFilter =
    OVERVIEW_CHANNELS.some((o) => o.value === filters.status) && filters.status !== "all"
      ? filters.status.slice(3)
      : "";
  const base = { ...filters, status: "all", source: "all" as const };
  const allRecent = recentQ.data ?? [];
  const recentAll = allRecent.filter(
    (m) =>
      (!channelFilter || m.channel === channelFilter) &&
      matchesLogFilters(
        { name: m.client_name, extra: m.preview, lastActivity: m.occurred_at },
        base,
      ),
  );
  const recent = recentAll.slice(0, 8);
  type PromiseLite = {
    client_name: string;
    channel: string;
    reason: string;
    promise_date: string;
    client_id?: string;
    recorded_at?: string;
  };
  const promisesAll = ((data?.promises ?? []) as PromiseLite[]).filter(
    (p) =>
      (!channelFilter || String(p.channel || "").toLowerCase() === channelFilter) &&
      matchesLogFilters(
        { name: p.client_name || p.client_id || "", lastActivity: p.recorded_at },
        base,
      ),
  );
  const promises = promisesAll.slice(0, 6);
  type ClientLite = {
    client_name: string;
    parent_name?: string;
    contact_person?: string;
    email?: string;
    phone?: string;
    collection_amount: number;
    overdue_total?: number;
  };
  const visibleClients = (clients as ClientLite[]).filter((c) =>
    matchesLogFilters(
      {
        name: `${c.client_name} ${c.parent_name || ""}`,
        contact: c.contact_person,
        extra: `${c.email || ""} ${c.phone || ""}`,
      },
      { ...base, range: "all" },
    ),
  );
  type QueueLite = {
    client_name: string;
    queue_status?: string;
    preferred_channel?: string;
    sent_date?: string;
    created_date?: string;
    collection_amount: number;
  };
  const visibleQueue = (queue as QueueLite[]).filter(
    (q) =>
      String(q.queue_status || "").toUpperCase() !== "STALE" &&
      (!channelFilter || String(q.preferred_channel || "").toLowerCase() === channelFilter) &&
      matchesLogFilters({ name: q.client_name, lastActivity: q.sent_date || q.created_date }, base),
  );
  const outstanding = visibleClients.reduce((sum, c) => sum + Number(c.collection_amount), 0);
  const overdueSum = visibleClients.reduce((sum, c) => sum + Number(c.overdue_total || 0), 0);
  const overdueAccounts = visibleClients.filter((c) => Number(c.overdue_total || 0) > 0).length;
  // "In the queue" = still to be sent; already sent and skipped (by a rule) are shown apart.
  const qb = queueBreakdown(visibleQueue as unknown as Record<string, unknown>[]);
  const replies = recentAll.filter((m) => m.direction === "inbound").length;
  // Clients contacted today through /call in #Sales (their queue row was sent today by /call).
  const todayManila = new Date(Date.now() + 8 * 3600000).toISOString().slice(0, 10);
  const callCmdToday = (
    queue as { trigger_source?: string; sent_date?: string; collection_amount?: number }[]
  ).filter(
    (q) =>
      String(q.trigger_source || "").toUpperCase() === "CLIQ_CALL" &&
      !!q.sent_date &&
      new Date(new Date(q.sent_date).getTime() + 8 * 3600000).toISOString().slice(0, 10) ===
        todayManila,
  );
  // Without filters, use the same this-cycle numbers as Reports so both pages agree.
  const filtersActive = !!(filters.q || channelFilter || filters.range !== "all");
  const cycle = (
    latestRun as
      | { results?: { client_replies: number; clients_replied: number; promises: number } }
      | undefined
  )?.results;

  return (
    <AppShell
      title="Collections Overview"
      subtitle={`Daily overdue run · ${latestRun ? shortDate(latestRun.run_date) : "no runs yet"} · live`}
      actions={
        <RefreshButton
          isFetching={isFetching || recentQ.isFetching}
          onRefresh={() => {
            refetchFresh();
            recentQ.refetch();
          }}
        />
      }
    >
      <div className="mb-5">
        {accountFilter.bar && <div className="mb-5">{accountFilter.bar}</div>}
        <LogFilterBar
          filters={filters}
          onChange={setFilters}
          onClear={clearFilters}
          shown={recentAll.length}
          total={allRecent.length}
          statusOptions={OVERVIEW_CHANNELS}
          hideSource
          searchPlaceholder="Search client or message…"
        />
      </div>
      {isLoading ? <SkeletonCards /> : null}
      {error ? <p className="text-sm text-destructive">Could not load overview data.</p> : null}

      <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
        <StatCard
          label="Total outstanding"
          value={peso(outstanding)}
          hint={`${visibleClients.length} accounts, internal accounts included · ${peso(overdueSum)} overdue (${overdueAccounts} accounts)`}
          tone="primary"
        />
        <StatCard
          label="Conversations"
          value={String(recentAll.length)}
          hint={
            channelFilter
              ? channelFilter.toUpperCase()
              : "Email threads, SMS / Viber / WhatsApp chats and calls"
          }
        />
        <StatCard
          label="Client replies"
          value={String(filtersActive ? replies : (cycle?.client_replies ?? replies))}
          hint={
            filtersActive
              ? "Matching filters"
              : `This cycle · ${cycle?.clients_replied ?? 0} clients (as of the last run)`
          }
        />
        <StatCard
          label="Payment promises"
          value={String(
            filtersActive ? promisesAll.length : (cycle?.promises ?? promisesAll.length),
          )}
          hint={filtersActive ? "Matching filters" : "This cycle · recorded by the AI agents"}
        />
        <StatCard
          label="In the queue"
          value={String(qb.waiting)}
          hint={`n8n queue · ${peso(qb.waitingAmount)} waiting · ${qb.sent} sent · ${qb.skipped} skipped this cycle`}
        />
        <StatCard
          label="Contacted manually today"
          value={String(callCmdToday.length)}
          hint={
            callCmdToday.length
              ? `clients contacted from the dashboard · ${peso(callCmdToday.reduce((t, q) => t + Number(q.collection_amount || 0), 0))}`
              : "No manual contact yet today"
          }
        />
      </div>

      <ArInsights />

      <div className="mt-5 grid gap-5 xl:grid-cols-3">
        <div className="xl:col-span-2 space-y-5">
          <Panel title="Channel activity" description="Sent today vs. daily provider limit">
            <ul className="divide-y divide-border">
              {CHANNELS.map((ch) => {
                const counter = counters.find((c: { channel: string }) => c.channel === ch.id);
                const pct = counter
                  ? Math.min(100, (counter.sent_count / counter.daily_limit) * 100)
                  : 0;
                return (
                  <li key={ch.id} className="flex items-center gap-4 px-4 py-3">
                    <div className="w-32 shrink-0">
                      <ChannelBadge channel={ch.id} />
                    </div>
                    <div className="min-w-0 flex-1">
                      <div className="h-2 overflow-hidden rounded-full bg-muted">
                        <div
                          className="h-full rounded-full"
                          style={{ width: `${pct}%`, backgroundColor: ch.colorVar }}
                        />
                      </div>
                      <p className="mt-1 text-xs text-muted-foreground">
                        {counter?.sent_count ?? 0} sent today of {counter?.daily_limit ?? 0} limit
                      </p>
                    </div>
                  </li>
                );
              })}
            </ul>
          </Panel>

          <Panel
            title="Latest communications"
            description="Newest events pulled from every provider"
          >
            <ul className="divide-y divide-border">
              {recent.map((m, i) => (
                <li key={i} className="flex flex-wrap items-start gap-3 px-4 py-3">
                  <div className="flex w-full items-center justify-between gap-2 sm:w-auto sm:flex-1">
                    <div className="min-w-0">
                      <div className="flex items-center gap-2">
                        <ChannelBadge channel={m.channel} />
                        <span className="text-sm font-semibold">{m.client_name}</span>
                        <span className="text-[11px] uppercase tracking-wide text-muted-foreground">
                          {m.direction}
                        </span>
                      </div>
                      <p className="mt-1 line-clamp-1 text-sm text-muted-foreground">{m.preview}</p>
                    </div>
                  </div>
                  <div className="flex items-center gap-2">
                    {m.status ? <StatusPill status={m.status} /> : null}
                    <span className="text-xs text-muted-foreground">{timeAgo(m.occurred_at)}</span>
                  </div>
                </li>
              ))}
              {!isLoading && recent.length === 0 ? (
                <li className="px-4 py-6 text-center text-sm text-muted-foreground">
                  No activity yet.
                </li>
              ) : null}
            </ul>
          </Panel>
        </div>

        <div className="space-y-5">
          <Panel title="Today's queue" description="From the n8n daily overdue run">
            <ul className="divide-y divide-border">
              {(visibleQueue as typeof queue)
                .slice(0, 6)
                .map(
                  (q: {
                    queue_id: string;
                    client_name: string;
                    queue_status: string;
                    collection_amount: number;
                    due_date: string;
                    preferred_channel: string;
                    fallback_channel: string;
                  }) => (
                    <li key={q.queue_id} className="px-4 py-3">
                      <div className="flex items-center justify-between gap-2">
                        <span className="truncate text-sm font-semibold">{q.client_name}</span>
                        <StatusPill status={q.queue_status.toLowerCase()} />
                      </div>
                      <p className="mt-1 text-xs text-muted-foreground">
                        {peso(q.collection_amount)} · due {shortDate(q.due_date)}
                      </p>
                      <div className="mt-1.5 flex items-center gap-1.5">
                        {q.preferred_channel ? (
                          <ChannelBadge channel={q.preferred_channel.toLowerCase()} />
                        ) : (
                          <span className="text-[11px] text-muted-foreground">
                            No channel on file
                          </span>
                        )}
                        {q.fallback_channel ? (
                          <>
                            <span className="text-[11px] text-muted-foreground">fallback →</span>
                            <ChannelBadge channel={q.fallback_channel.toLowerCase()} />
                          </>
                        ) : null}
                      </div>
                    </li>
                  ),
                )}
              {!isLoading && queue.length === 0 ? (
                <li className="px-4 py-6 text-center text-sm text-muted-foreground">
                  Nothing queued yet.
                </li>
              ) : null}
            </ul>
          </Panel>

          <Panel title="Recent payment promises" description="Recorded by the AI reply agent">
            {promises.length === 0 ? (
              <p className="px-4 py-6 text-center text-sm text-muted-foreground">
                None recorded yet.
              </p>
            ) : (
              <ul className="divide-y divide-border">
                {promises.map(
                  (
                    p: {
                      client_name: string;
                      channel: string;
                      reason: string;
                      promise_date: string;
                    },
                    i: number,
                  ) => (
                    <li key={i} className="px-4 py-3">
                      <div className="flex items-center justify-between gap-2">
                        <span className="truncate text-sm font-semibold">{p.client_name}</span>
                        <ChannelBadge channel={p.channel} />
                      </div>
                      <p className="mt-1 text-xs text-muted-foreground">
                        {reasonLabel(p.reason)} · by {shortDate(p.promise_date)}
                      </p>
                    </li>
                  ),
                )}
              </ul>
            )}
          </Panel>

          {latestRun ? (
            <Panel
              title="Daily run summary"
              description={`${shortDate(latestRun.run_date)} · n8n weekly run, internal accounts left out`}
            >
              <dl className="grid grid-cols-2 gap-px bg-border">
                {[
                  ["Processed", String(latestRun.total_processed)],
                  ["Outstanding", peso(latestRun.total_outstanding)],
                  ["Viber queued", String(latestRun.viber_queued)],
                  ["Email queued", String(latestRun.email_queued)],
                  [
                    "No contact",
                    `${latestRun.no_contact_count} · ${peso(latestRun.no_contact_amount)}`,
                  ],
                  [
                    "Email only",
                    `${latestRun.email_only_count} · ${peso(latestRun.email_only_amount)}`,
                  ],
                ].map(([label, value]) => (
                  <div key={label} className="bg-card px-4 py-3">
                    <dt className="text-[11px] uppercase tracking-wider text-muted-foreground">
                      {label}
                    </dt>
                    <dd className="mt-0.5 text-sm font-semibold">{value}</dd>
                  </div>
                ))}
              </dl>
            </Panel>
          ) : null}
        </div>
      </div>
    </AppShell>
  );
}
