import { createFileRoute } from "@tanstack/react-router";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { AppShell } from "@/components/AppShell";
import { Panel, StatCard, RefreshButton } from "@/components/collections/Bits";
import { getHandlerName } from "@/lib/handler-name";
import { downloadCsv } from "@/lib/csv";
import { FIX_CSV_HEADER, fixCsvRows, type EngineFixItem } from "@/lib/engine-fix";

export const Route = createFileRoute("/engine")({
  head: () => ({ meta: [{ title: "Reminder Engine | Rare Global Food Collections" }] }),
  component: EnginePage,
});

interface Status {
  configured?: boolean;
  mode: string;
  outbound_enabled: boolean;
  kill: { all: boolean; voice: boolean; paused: string[] } | null;
  blocked: boolean;
  blocked_by: string[];
  scheduler: { enabled: boolean; last_runs: Record<string, string | null> };
}
interface Alert {
  id: number;
  severity: "info" | "warning" | "urgent";
  category: string;
  title: string;
  detail: string;
  suggested_fix: string;
  last_seen: string | null;
  occurrences: number;
}
interface QRow {
  id: number;
  payer: string;
  kind: string;
  channel: string | null;
  status: string;
  reason: string | null;
  shadow: boolean;
  contact_number: string | null;
  contact_email: string | null;
  invoice_count: number;
  overdue_total: number | null;
  attempts: number;
}
interface NotReached {
  id: number;
  payer: string | null;
  contact_number: string | null;
  reason: string | null;
  attempts: number;
}
interface Readiness {
  ready_for_review: boolean;
  checks: { id: string; ok: boolean; detail: string }[];
  manual: string[];
}
interface Compare {
  error?: string;
  warning?: string;
  agree: number;
  agreement_pct: number;
  counts: Record<string, number>;
  differences: {
    client: string;
    kind: string;
    core_reason?: string | null;
    n8n_status?: string | null;
  }[];
}
type FixItem = EngineFixItem;

const CHANNELS = ["sms", "viber", "whatsapp", "email"];
const SEVERITY: Record<string, string> = {
  urgent: "bg-red-100 text-red-800",
  warning: "bg-amber-100 text-amber-800",
  info: "bg-slate-100 text-slate-700",
};
const MODE_LABEL: Record<string, string> = {
  n8n: "n8n is in charge (nothing here sends)",
  shadow: "Shadow: the engine runs beside n8n and reaches nobody",
  core: "The engine is in charge",
};

async function get<T>(view: string, qs = ""): Promise<T> {
  const res = await fetch(`/api/engine?view=${view}${qs}`);
  if (!res.ok) throw new Error(`${view}: ${res.status}`);
  return (await res.json()) as T;
}

function useEngineAction() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async (body: Record<string, unknown>) => {
      const who = getHandlerName();
      if (!who) throw new Error("Your name is needed");
      const res = await fetch("/api/engine", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ ...body, who }),
      });
      const out = (await res.json().catch(() => ({}))) as {
        error?: string;
        detail?: string;
        result?: string;
      };
      if (!res.ok) throw new Error(out.error ?? out.detail ?? `failed (${res.status})`);
      return out;
    },
    onSettled: () => void qc.invalidateQueries({ queryKey: ["engine"] }),
    onError: (e) => window.alert(String(e instanceof Error ? e.message : e)),
  });
}

function EnginePage() {
  const [filters, setFilters] = useState({ status: "", kind: "", q: "" });
  const opts = { refetchInterval: 30_000 } as const;
  const status = useQuery({
    queryKey: ["engine", "status"],
    queryFn: () => get<Status>("status"),
    ...opts,
  });
  const alerts = useQuery({
    queryKey: ["engine", "alerts"],
    queryFn: () => get<{ items: Alert[] }>("alerts"),
    ...opts,
  });
  const missed = useQuery({
    queryKey: ["engine", "missed"],
    queryFn: () => get<{ items: NotReached[] }>("call-not-reached"),
    ...opts,
  });
  const fix = useQuery({
    queryKey: ["engine", "fix"],
    queryFn: () => get<{ items: FixItem[] }>("contacts-to-fix"),
    ...opts,
  });
  const ready = useQuery({
    queryKey: ["engine", "ready"],
    queryFn: () => get<Readiness>("readiness"),
    ...opts,
  });
  const compare = useQuery({
    queryKey: ["engine", "compare"],
    queryFn: () => get<Compare>("shadow-compare"),
    ...opts,
  });
  const qs = Object.entries(filters)
    .filter(([, v]) => v)
    .map(([k, v]) => `&${k}=${encodeURIComponent(v)}`)
    .join("");
  const queue = useQuery({
    queryKey: ["engine", "queue", qs],
    queryFn: () =>
      get<{ cycle: { id: number; start_at: string } | null; rows: QRow[] }>("queue", qs),
    ...opts,
  });
  const act = useEngineAction();
  const s = status.data;
  const refresh = () =>
    void Promise.all([status, alerts, missed, fix, queue, ready, compare].map((q) => q.refetch()));
  const kill = (key: string, on: boolean) => {
    const reason = window.prompt(
      on ? `Why stop "${key}"? (recorded)` : `Why turn "${key}" back on? (recorded)`,
    );
    if (reason?.trim()) act.mutate({ action: "kill-switch", key, on, reason: reason.trim() });
  };
  const paused = new Set(s?.kill?.paused ?? []);
  const open = alerts.data?.items ?? [];

  if (s && s.configured === false)
    return (
      <AppShell title="Reminder Engine" subtitle="Not connected">
        <p className="text-sm text-muted-foreground">
          The backend (CORE_URL / CORE_API_KEY) is not set up yet.
        </p>
      </AppShell>
    );

  return (
    <AppShell
      title="Reminder Engine"
      subtitle="The new backend that will replace the n8n reminders · alerts show here only"
      actions={<RefreshButton onRefresh={refresh} isFetching={status.isFetching} />}
    >
      <div className="space-y-6">
        <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
          <StatCard label="Mode" value={s?.mode ?? "…"} hint={MODE_LABEL[s?.mode ?? ""] ?? ""} />
          <StatCard
            label="Sending"
            value={s ? (s.blocked ? "Blocked" : "Allowed") : "…"}
            hint={s?.blocked_by.join(", ") || "nothing is blocking sends"}
          />
          <StatCard
            label="Open alerts"
            value={String(open.length)}
            hint={`${open.filter((a) => a.severity === "urgent").length} urgent`}
          />
          <StatCard
            label="Not reached by phone"
            value={String(missed.data?.items.length ?? 0)}
            hint="AR decides: Call again or call by hand"
          />
        </div>

        <Panel
          title="Kill switch"
          description="Stops sending at once. Every switch is recorded with your name and reason."
        >
          <div className="flex flex-wrap items-center gap-2 p-4">
            <button
              type="button"
              onClick={() => kill("all", !s?.kill?.all)}
              disabled={!s?.kill}
              className={`rounded-full px-4 py-1.5 text-xs font-bold ${s?.kill?.all ? "bg-red-600 text-white" : "border border-red-300 text-red-700"}`}
            >
              {s?.kill?.all ? "ALL STOPPED: turn back on" : "STOP EVERYTHING"}
            </button>
            <button
              type="button"
              onClick={() => kill("voice", !s?.kill?.voice)}
              disabled={!s?.kill}
              className={`rounded-full px-3 py-1.5 text-xs font-semibold ${s?.kill?.voice ? "bg-red-600 text-white" : "border border-border"}`}
            >
              {s?.kill?.voice ? "Calls stopped: turn on" : "Stop calls"}
            </button>
            {CHANNELS.map((c) => (
              <button
                key={c}
                type="button"
                onClick={() => kill(c, !paused.has(c))}
                disabled={!s?.kill}
                className={`rounded-full px-3 py-1.5 text-xs font-semibold capitalize ${paused.has(c) ? "bg-amber-500 text-white" : "border border-border"}`}
              >
                {paused.has(c) ? `${c} paused: resume` : `Pause ${c}`}
              </button>
            ))}
            {!s?.kill && s ? (
              <span className="text-xs font-semibold text-red-700">
                Switch state unreadable: sending is blocked.
              </span>
            ) : null}
          </div>
        </Panel>

        <Panel
          title="Alerts"
          description="Problems and to-dos found by the engine. Health alerts clear themselves."
        >
          {open.length === 0 ? (
            <p className="p-4 text-sm text-muted-foreground">
              {s?.mode === "core"
                ? "Nothing needs attention."
                : "No alerts. The engine's jobs are switched off until go-live, so nothing is checking yet: an empty list does not mean healthy."}
            </p>
          ) : (
            <ul className="divide-y divide-border">
              {open.map((a) => (
                <li key={a.id} className="flex items-start justify-between gap-3 p-4">
                  <div className="min-w-0">
                    <p className="text-sm font-semibold">
                      <span
                        className={`mr-2 rounded-full px-2 py-0.5 text-[11px] font-bold uppercase ${SEVERITY[a.severity]}`}
                      >
                        {a.severity}
                      </span>
                      {a.title}
                    </p>
                    <p className="mt-1 whitespace-pre-line text-xs text-muted-foreground">
                      {a.detail}
                    </p>
                    {a.suggested_fix ? (
                      <p className="mt-1 text-xs">What to do: {a.suggested_fix}</p>
                    ) : null}
                  </div>
                  <button
                    type="button"
                    onClick={() => act.mutate({ action: "resolve-alert", id: a.id })}
                    className="shrink-0 rounded-full border border-border px-3 py-1 text-xs font-semibold hover:bg-accent"
                  >
                    Dismiss
                  </button>
                </li>
              ))}
            </ul>
          )}
        </Panel>

        <Panel
          title="Call not reached"
          description="Grace tried twice. Press Call again for one more call now, or phone them yourself."
        >
          {(missed.data?.items.length ?? 0) === 0 ? (
            <p className="p-4 text-sm text-muted-foreground">Nobody is waiting for a call.</p>
          ) : (
            <table className="w-full text-sm">
              <tbody>
                {missed.data!.items.map((m) => (
                  <tr key={m.id} className="border-t border-border">
                    <td className="px-4 py-2 font-semibold">{m.payer ?? "?"}</td>
                    <td className="px-4 py-2 tabular-nums">{m.contact_number ?? ""}</td>
                    <td className="px-4 py-2 text-xs text-muted-foreground">{m.reason ?? ""}</td>
                    <td className="px-4 py-2 text-right">
                      <button
                        type="button"
                        disabled={act.isPending}
                        onClick={() => {
                          if (
                            window.confirm(
                              `Place one more call to ${m.payer ?? "this client"} now?`,
                            )
                          )
                            act.mutate({ action: "call-again", id: m.id });
                        }}
                        className="rounded-full bg-primary px-3 py-1 text-xs font-bold text-primary-foreground disabled:opacity-60"
                      >
                        Call again
                      </button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </Panel>

        <Panel
          title="This week's engine queue"
          description={
            queue.data?.cycle
              ? `Cycle starting ${new Date(queue.data.cycle.start_at).toLocaleDateString("en-PH")}`
              : "No cycle built yet (a dry run is not saved; the queue fills after a real shadow build)"
          }
          action={
            <a
              href="/api/engine?view=weekly.csv"
              className="rounded-full border border-border px-3 py-1 text-xs font-semibold hover:bg-accent"
            >
              Weekly report (CSV)
            </a>
          }
        >
          <div className="flex flex-wrap gap-2 border-b border-border p-3">
            <input
              value={filters.q}
              onChange={(e) => setFilters({ ...filters, q: e.target.value })}
              placeholder="Search client or number"
              className="rounded-lg border border-border bg-card px-3 py-1.5 text-xs"
            />
            <select
              value={filters.kind}
              onChange={(e) => setFilters({ ...filters, kind: e.target.value })}
              className="rounded-lg border border-border bg-card px-2 py-1.5 text-xs"
            >
              <option value="">Text and call</option>
              <option value="TEXT">Text</option>
              <option value="CALL">Call</option>
            </select>
            <input
              value={filters.status}
              onChange={(e) => setFilters({ ...filters, status: e.target.value.toUpperCase() })}
              placeholder="Status e.g. SENT"
              className="w-32 rounded-lg border border-border bg-card px-3 py-1.5 text-xs"
            />
          </div>
          <div className="overflow-x-auto">
            <table className="w-full text-xs">
              <thead className="text-left text-muted-foreground">
                <tr>
                  {["Client", "Kind", "Channel", "Status", "Why", "Overdue", "Tries"].map((h) => (
                    <th key={h} className="px-3 py-2 font-semibold">
                      {h}
                    </th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {(queue.data?.rows ?? []).map((r) => (
                  <tr key={r.id} className="border-t border-border">
                    <td className="px-3 py-2 font-semibold">
                      {r.payer}
                      {r.shadow ? (
                        <span className="ml-1 text-[10px] text-muted-foreground">(shadow)</span>
                      ) : null}
                    </td>
                    <td className="px-3 py-2">{r.kind}</td>
                    <td className="px-3 py-2">{r.channel ?? "none"}</td>
                    <td className="px-3 py-2 font-semibold">{r.status}</td>
                    <td className="px-3 py-2 text-muted-foreground">{r.reason ?? ""}</td>
                    <td className="px-3 py-2 tabular-nums">
                      {r.overdue_total == null
                        ? ""
                        : Number(r.overdue_total).toLocaleString("en-PH", {
                            minimumFractionDigits: 2,
                          })}
                    </td>
                    <td className="px-3 py-2 tabular-nums">{r.attempts}</td>
                  </tr>
                ))}
              </tbody>
            </table>
            {(queue.data?.rows.length ?? 0) === 0 ? (
              <p className="p-4 text-sm text-muted-foreground">No rows.</p>
            ) : null}
          </div>
        </Panel>

        {(fix.data?.items.length ?? 0) > 0 ? (
          <Panel
            title="Contacts to fix"
            description="Clients the engine cannot reach until the contact is corrected in Zoho."
            action={
              <button
                type="button"
                className="rounded-md border border-border px-3 py-1.5 text-xs font-semibold hover:bg-muted"
                onClick={() =>
                  downloadCsv(
                    `contacts-to-fix-${new Date().toISOString().slice(0, 10)}`,
                    FIX_CSV_HEADER,
                    fixCsvRows(fix.data!.items),
                  )
                }
              >
                Download CSV
              </button>
            }
          >
            <ul className="divide-y divide-border text-sm">
              {fix.data!.items.map((f, i) => (
                <li key={i} className="px-4 py-2">
                  <span className="font-semibold">{f.payer_name}</span>{" "}
                  <span className="rounded bg-amber-100 px-1.5 py-0.5 text-xs text-amber-800">
                    {f.label || f.code}
                  </span>
                  {f.chain ? (
                    <p className="mt-1 text-xs text-muted-foreground">
                      Accounts involved: {f.chain}
                    </p>
                  ) : null}
                  <p className="mt-1 text-xs text-muted-foreground">Invoices: {f.detail}</p>
                  {f.how_to_fix ? <p className="mt-1 text-xs">How to fix: {f.how_to_fix}</p> : null}
                </li>
              ))}
            </ul>
          </Panel>
        ) : null}
      </div>
    </AppShell>
  );
}
