import { CallFollowUps } from "@/components/collections/CallFollowUps";
import { weekFigures, weekQueue } from "@/lib/overview-calc";
import { createFileRoute, Link } from "@tanstack/react-router";
import { SkeletonCards } from "@/components/collections/Skeleton";
import { useQuery } from "@tanstack/react-query";
import { useAccountFilter } from "@/components/collections/AccountFilters";
import { useMemo, useRef, useState } from "react";
import { LogFilterBar } from "@/components/collections/LogFilters";
import { matchesLogFilters, useLogFilters } from "@/lib/log-filters";
import { AppShell } from "@/components/AppShell";
import { ArInsights } from "@/components/collections/ArInsights";
import { recentPromises } from "@/lib/recent-promises";
import { plural } from "@/lib/inbox-format";
import { stripQuoted } from "@/lib/strip-quoted";
import { outstandingBreakdown, type BreakdownClient } from "@/lib/outstanding-breakdown";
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
      { title: "Overview | Rare Global Food Finance Hub" },
      {
        name: "description",
        content:
          "Live overdue-reminder overview across SMS, Email and Voice for Rare Global Food accounts receivable.",
      },
      { property: "og:title", content: "Home | Rare Global Food" },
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

// The Overview's sources, each loaded on its own: one that fails leaves only its own figures blank (and is named),
// never the whole page.
const SOURCES = {
  clients: "the client list",
  queue: "the reminder queue",
  counters: "today's channel counters",
  week: "this week's report",
  status: "the sending status",
  plan: "today's contact plan",
  promises: "the promises",
} as const;
type SourceKey = keyof typeof SOURCES;
// Rows as the list routes send them (each page types the fields it reads).
// eslint-disable-next-line @typescript-eslint/no-explicit-any
type AnyRow = any;

const manilaToday = () => new Date(Date.now() + 8 * 3600000).toISOString().slice(0, 10);

async function getJson(url: string): Promise<Record<string, unknown>> {
  const r = await fetch(url);
  if (!r.ok) throw new Error(`${url} answered ${r.status}`);
  return (await r.json()) as Record<string, unknown>;
}

function useOverviewData() {
  const freshRequest = useRef(false);
  const query = useQuery({
    queryKey: ["overview-core"],
    queryFn: async () => {
      const suffix = freshRequest.current ? "?fresh=1" : "";
      try {
        const urls: Record<SourceKey, string> = {
          clients: "/api/clients-list",
          queue: `/api/reminder-queue-list${suffix}`,
          counters: `/api/channel-counters${suffix}`,
          week: `/api/period-report?kind=weekly&date=${manilaToday()}`,
          status: "/api/engine?view=status",
          plan: "/api/engine?view=plan",
          promises: "/api/promise-history",
        };
        const keys = Object.keys(urls) as SourceKey[];
        const settled = await Promise.allSettled(keys.map((k) => getJson(urls[k])));
        const got: Partial<Record<SourceKey, Record<string, unknown>>> = {};
        const failed: string[] = [];
        settled.forEach((r, i) => {
          if (r.status === "fulfilled") got[keys[i]!] = r.value;
          else failed.push(SOURCES[keys[i]!]);
        });
        return {
          clients: (got.clients?.["clients"] as AnyRow[]) ?? [],
          queue: (got.queue?.["queue"] as AnyRow[]) ?? [],
          counters: (got.counters?.["counters"] as unknown[]) ?? [],
          dailyLimit: (got.counters?.["daily_limit"] as number | null | undefined) ?? null,
          week: (got.week as Parameters<typeof weekFigures>[0]) ?? null,
          status: (got.status as { blocked?: boolean; blocked_by?: string[] } | undefined) ?? null,
          plan:
            (got.plan as { days?: { date: string; clients?: PlanClient[] }[] } | undefined) ?? null,
          promises: (got.promises?.["promises"] as AnyRow[]) ?? [],
          failed,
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

interface PlanClient {
  client: string;
  planned_by: string;
  text: string;
  call: string;
}
const STATUS_WORD: Record<string, string> = {
  PENDING: "ready",
  WAITING_SCHEDULE: "waiting",
  WAITING_QUOTA: "daily limit",
  SENT: "sent",
  DELIVERED: "delivered",
  LOCKED: "answered",
  CALLING: "calling",
  CALL_NOT_REACHED: "not reached",
  FAILED: "failed",
  SUPPRESSED: "paused",
};
const word = (st: string) => (st ? (STATUS_WORD[st] ?? st.toLowerCase()) : "—");
const vsLastWeek = (before: number | null | undefined, fmt: (n: number) => string = String) =>
  before == null ? "" : ` · last week ${fmt(before)}`;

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
        get("/api/conversations?channel=whatsapp"),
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
      // WhatsApp now lives in the backend's inbox (the old n8n list route was removed).
      for (const c of waRes["items"] || []) {
        const last = c.last;
        if (last) {
          recent.push({
            channel: "whatsapp",
            client_name: c.client_name,
            preview: last.text,
            direction: last.author === "client" ? "inbound" : "outbound",
            occurred_at: last.at,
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
          preview: stripQuoted(t.lastMessagePreview), // never the quoted earlier message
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
  const [breakdownOpen, setBreakdownOpen] = useState(false); // tap to open: phones have no hover
  // The same list as Reminders > Approve: used to split Total outstanding into its groups.
  const approvalsQ = useQuery({
    queryKey: ["contact-approvals"],
    queryFn: async () => {
      const r = await fetch("/api/contact-approvals");
      if (!r.ok) throw new Error("Approvals fetch failed");
      return ((await r.json()).items ?? []) as unknown[];
    },
    refetchInterval: 600000,
  });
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
  // Today's counters only (the backend lists past days too): the weekly reminders, not AI replies or manual sends.
  const counters = (
    (data?.counters ?? []) as {
      channel: string;
      date?: string;
      sent_count: number;
      daily_limit: number;
    }[]
  ).filter((c) => !c.date || c.date === manilaToday());
  const dailyLimit = data?.dailyLimit ?? null;
  const week = weekFigures(data?.week ?? null);
  const locked = data?.status ? data.status.blocked === true : null;
  const today = manilaToday();
  const dueToday = data?.plan
    ? (data.plan.days?.find((d) => d.date === today)?.clients ?? [])
    : null;
  // Shared filters (search, channel, period) narrow every card and list on this page.
  const [filters, setFilters, clearFilters] = useLogFilters("overview");
  // The weekly figures come from the backend's report, which knows nothing of these filters: say so when one is on.
  const filtered =
    accountFilter.active ||
    filters.q.trim() !== "" ||
    filters.status !== "all" ||
    filters.range !== "all";
  const allNote = filtered ? " · all clients, filters not applied" : "";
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
    status?: string;
  };
  const promisesAll = ((data?.promises ?? []) as PromiseLite[]).filter(
    (p) =>
      p.status !== "cancelled" && // a cancelled promise (wrong or test) is no promise
      (!channelFilter || String(p.channel || "").toLowerCase() === channelFilter) &&
      matchesLogFilters(
        { name: p.client_name || p.client_id || "", lastActivity: p.recorded_at },
        base,
      ),
  );
  // Each client's newest promise only, with its state (open, past due, kept, broken): Prince, 16 Dec.
  const since30 = Date.now() - 30 * 864e5; // the last 30 days only (Overview review, 16 Dec)
  const promises = recentPromises(
    promisesAll.filter((p) => (new Date(p.recorded_at ?? "").getTime() || 0) >= since30),
    today,
  ).slice(0, 6);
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
  const breakdown = outstandingBreakdown(
    ((approvalsQ.data ?? []) as (BreakdownClient & { client_name: string })[]).filter((c) =>
      matchesLogFilters({ name: c.client_name }, { ...base, range: "all" }),
    ),
  );
  const outstanding = visibleClients.reduce((sum, c) => sum + Number(c.collection_amount), 0);
  const overdueSum = visibleClients.reduce((sum, c) => sum + Number(c.overdue_total || 0), 0);
  const overdueAccounts = visibleClients.filter((c) => Number(c.overdue_total || 0) > 0).length;
  const overduePct = outstanding > 0 ? Math.round((overdueSum / outstanding) * 100) : 0;
  // This week's queue by client (approved clients only): contacted, waiting, paused, needs attention.
  const wq = weekQueue(visibleQueue as unknown as Record<string, unknown>[]);
  const pesoShort = peso; // one money format on the Overview (Overview review, 16 Dec)

  return (
    <AppShell
      title="Home"
      subtitle={`Overview: ${week ? `week of ${week.week}` : "this week"}, Monday to Sunday`}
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
          unit="messages"
          shown={recentAll.length}
          total={allRecent.length}
          statusOptions={OVERVIEW_CHANNELS}
          hideSource
          searchPlaceholder="Search client or message…"
        />
      </div>
      {isLoading ? <SkeletonCards /> : null}
      {error ? <p className="text-sm text-destructive">Could not load overview data.</p> : null}
      {data?.failed.length ? (
        <p className="mb-3 text-xs text-muted-foreground">
          Some figures could not be loaded: {data.failed.join(", ")}. The rest is up to date.
        </p>
      ) : null}

      <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
        <div
          role="button"
          tabIndex={0}
          aria-expanded={breakdownOpen}
          onClick={() => setBreakdownOpen((v) => !v)}
          onKeyDown={(e) => {
            if (e.key === "Enter" || e.key === " ") {
              e.preventDefault();
              setBreakdownOpen((v) => !v);
            }
          }}
          className="group relative cursor-pointer"
        >
          <StatCard
            label="Total outstanding"
            value={peso(outstanding)}
            hint={`${visibleClients.length} accounts with unpaid invoices`}
            tone="primary"
          />
          <div
            role="group"
            aria-label="Total outstanding breakdown"
            className={`absolute left-0 top-full z-30 mt-2 w-80 rounded-xl border border-border bg-card p-3 text-sm text-foreground shadow-lg group-hover:block ${breakdownOpen ? "block" : "hidden"}`}
          >
            <p className="mb-2 text-[11px] font-semibold uppercase tracking-wider text-muted-foreground">
              How the total is calculated
            </p>
            <div className="mb-2 rounded-lg bg-muted/60 p-2 text-xs tabular-nums">
              <div className="flex justify-between gap-3">
                <span>Overdue (past due date)</span>
                <span>{peso(overdueSum)}</span>
              </div>
              <div className="flex justify-between gap-3">
                <span>+ Not yet due</span>
                <span>{peso(outstanding - overdueSum)}</span>
              </div>
              <div className="mt-1 flex justify-between gap-3 border-t border-border pt-1 font-semibold">
                <span>= Total outstanding</span>
                <span>{peso(outstanding)}</span>
              </div>
              <p className="mt-1 text-[11px] text-muted-foreground">
                Unpaid balance of every open invoice in Zoho Books. The Clients page shows the same
                figures per client.
              </p>
            </div>
            <p className="mb-1 text-[11px] font-semibold uppercase tracking-wider text-muted-foreground">
              Split by reminder group
            </p>
            {breakdown.map((b) => (
              <div key={b.key} className="flex items-baseline justify-between gap-3 py-1">
                <span className="font-semibold">{b.label}</span>
                <span className="text-right tabular-nums">
                  {`${b.clients} ${b.clients === 1 ? "client" : "clients"} · ${peso(b.amount)}`}
                </span>
              </div>
            ))}
            <p className="mt-2 border-t border-border pt-2 text-[11px] text-muted-foreground">
              Same groups as Reminders: Overdue and Current only are on the Approve page, 5+
              branches on its own tab, Other accounts are never texted or called.
            </p>
          </div>
        </div>
        <StatCard
          label="Overdue"
          info="overdue"
          value={peso(overdueSum)}
          hint={`${overduePct}% of outstanding · ${overdueAccounts} accounts`}
        />
        <StatCard
          label="Approved this week"
          info="approved"
          value={week ? String(week.approved.now) : "—"}
          hint={
            week
              ? `clients · ${pesoShort(week.approvedAmount)} approved amount${vsLastWeek(week.approved.before)}${allNote}`
              : "not available"
          }
        />
        <StatCard
          label="Collected this week"
          info="collected"
          value={week ? peso(week.collected.now) : "—"}
          hint={
            week
              ? `on approved invoices${vsLastWeek(week.collected.before, peso)}${allNote}`
              : "not available"
          }
        />
        <StatCard
          label="Contacted this week"
          value={String(wq.contacted)}
          hint={`of ${wq.approved} approved clients${week ? ` · ${plural(week.texts.now, "text")} sent · ${plural(week.callsAnswered.now, "call")} answered` : ""}`}
        />
        <StatCard
          label="Waiting to be contacted"
          info="waiting"
          value={String(wq.waiting)}
          hint={`${pesoShort(wq.waitingAmount)} approved · ${wq.paused} paused (promise / escalation) · ${wq.needsAttention} failed or not reached`}
        />
        <StatCard
          label="Promises this week"
          value={week ? String(week.promises.now) : "—"}
          hint={
            week
              ? `${plural(week.replies.now, "message")} from ${plural(week.replyClients, "client")}${week.promises.before == null ? "" : ` · last week ${week.promises.before} promises`}${allNote}`
              : "not available"
          }
        />
        <StatCard
          label="Sending"
          value={locked == null ? "—" : locked ? "Locked" : "On"}
          hint={
            locked
              ? "Nothing goes out until sending is unlocked"
              : `Texts Mon–Fri 9:00–17:00, calls 12:00–18:00${dueToday ? ` · ${dueToday.length} due today` : ""}`
          }
        />
      </div>

      <ArInsights filtered={filtered} />

      <CallFollowUps />

      <div className="mt-5 grid gap-5 xl:grid-cols-3">
        <div className="xl:col-span-2 space-y-5">
          <Panel
            title="Channel activity"
            description="Weekly reminders only, sent today, against the daily limit (AI replies and manual sends not counted)"
          >
            <ul className="divide-y divide-border">
              {CHANNELS.map((ch) => {
                const counter = counters.find((c: { channel: string }) => c.channel === ch.id);
                const sent = counter?.sent_count ?? 0;
                const limit = counter?.daily_limit ?? dailyLimit ?? 0;
                const pct = limit ? Math.min(100, (sent / limit) * 100) : 0;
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
                        {`${sent} ${sent === 1 ? "reminder" : "reminders"} sent today${limit ? ` · daily limit ${limit}` : ""}`}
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
          <Panel
            title="Due today"
            description="Approved clients planned for today: their text and call"
          >
            <ul className="divide-y divide-border">
              {(dueToday ?? []).slice(0, 8).map((c, i) => (
                <li key={i} className="flex items-center justify-between gap-2 px-4 py-2.5">
                  <span className="truncate text-sm font-semibold">{c.client}</span>
                  <span className="shrink-0 text-xs text-muted-foreground">
                    text {word(c.text)} · call {word(c.call)}
                  </span>
                </li>
              ))}
              {dueToday && dueToday.length > 8 ? (
                <li className="px-4 py-2 text-xs text-muted-foreground">
                  and {dueToday.length - 8} more
                </li>
              ) : null}
              {!isLoading && (dueToday ?? []).length === 0 ? (
                <li className="px-4 py-6 text-center text-sm text-muted-foreground">
                  {dueToday ? "No client is planned for today." : "The plan could not be loaded."}
                </li>
              ) : null}
            </ul>
            <div className="border-t border-border px-4 py-2 text-right">
              <Link to="/queue" className="text-xs font-semibold text-primary hover:underline">
                Open the queue
              </Link>
            </div>
          </Panel>

          <Panel
            title="Recent payment promises"
            description="Last 30 days · each client's latest promise, recorded by the AI Reply Agent or Grace"
          >
            {promises.length === 0 ? (
              <p className="px-4 py-6 text-center text-sm text-muted-foreground">
                No promises in the last 30 days.
              </p>
            ) : (
              <ul className="divide-y divide-border">
                {promises.map((p, i) => (
                  <li key={i} className="px-4 py-3">
                    <div className="flex items-center justify-between gap-2">
                      <span className="truncate text-sm font-semibold">{p.client_name}</span>
                      <ChannelBadge channel={p.channel} />
                    </div>
                    <p className="mt-1 text-xs text-muted-foreground">
                      {reasonLabel(p.reason)} · by {shortDate(p.promise_date)} ·{" "}
                      <span
                        className={
                          p.state === "Past due" || p.state === "Broken"
                            ? "font-semibold text-destructive"
                            : p.state === "Kept"
                              ? "font-semibold text-success"
                              : ""
                        }
                      >
                        {p.state}
                      </span>
                    </p>
                  </li>
                ))}
              </ul>
            )}
          </Panel>

          {week ? (
            <Panel
              title="This week vs last week"
              description={`Week of ${week.week} · approved invoices only`}
            >
              <table className="w-full text-sm">
                <thead>
                  <tr className="text-left text-[11px] uppercase tracking-wider text-muted-foreground">
                    <th className="px-4 py-2 font-semibold"></th>
                    <th className="px-4 py-2 text-right font-semibold">This week</th>
                    <th className="px-4 py-2 text-right font-semibold">Last week</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-border tabular-nums">
                  {(
                    [
                      ["Clients approved", week.approved, String],
                      ["Texts sent", week.texts, String],
                      ["Calls placed", week.calls, String],
                      ["Calls answered", week.callsAnswered, String],
                      ["Manual texts and calls (AR)", week.manual, String],
                      ["Client replies", week.replies, String],
                      ["Promises", week.promises, String],
                      ["Collected", week.collected, pesoShort],
                    ] as [string, { now: number; before: number | null }, (n: number) => string][]
                  ).map(([label, v, fmt]) => (
                    <tr key={label}>
                      <td className="px-4 py-2 text-xs text-muted-foreground">{label}</td>
                      <td className="px-4 py-2 text-right font-semibold">{fmt(v.now)}</td>
                      <td className="px-4 py-2 text-right text-muted-foreground">
                        {v.before == null ? "—" : fmt(v.before)}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
              <div className="border-t border-border px-4 py-2 text-right">
                <Link to="/reports" className="text-xs font-semibold text-primary hover:underline">
                  Full report and Excel
                </Link>
              </div>
            </Panel>
          ) : null}
        </div>
      </div>
    </AppShell>
  );
}
