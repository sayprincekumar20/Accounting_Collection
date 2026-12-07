import { useState } from "react";
import { createFileRoute, Link } from "@tanstack/react-router";
import { useInfiniteQuery, useQuery } from "@tanstack/react-query";
import { AppShell } from "@/components/AppShell";
import { Panel, RefreshButton, StatCard } from "@/components/collections/Bits";
import { VerificationTabs } from "@/components/verification/VerificationTabs";
import { dvRequest, when } from "@/lib/dv";

export const Route = createFileRoute("/verification/logs")({
  head: () => ({ meta: [{ title: "Logs | Document Verification" }] }),
  component: LogsPage,
});

type LogRow = {
  id: number;
  at: string | null;
  level: string;
  component: string;
  logger: string;
  event: string | null;
  message: string;
  job_id: string | null;
  account_id: string | null;
  batch_id: string | null;
  details: { exception?: string } | null;
};
type Service = { last_beat: string | null; info: string; ok: boolean };
type Health = {
  services: Record<"scheduler" | "worker", Service>;
  queue: number | null;
  active_jobs: number;
  stuck_jobs: number;
  last_24h: {
    finished: number;
    failed: number;
    recovered: number;
    errors: number;
    warnings: number;
    workdrive_throttled: number;
  };
  alerts_to: string[];
};

const LEVEL_TONE: Record<string, string> = {
  ERROR: "bg-red-100 text-red-800",
  CRITICAL: "bg-red-200 text-red-900",
  WARNING: "bg-amber-100 text-amber-800",
  INFO: "bg-muted text-muted-foreground",
};
const PERIODS = [
  { id: "1h", label: "Last hour", hours: 1 },
  { id: "24h", label: "Last 24 hours", hours: 24 },
  { id: "7d", label: "Last 7 days", hours: 24 * 7 },
  { id: "30d", label: "Last 30 days", hours: 24 * 30 },
  { id: "all", label: "All (90 days)", hours: 0 },
];
const field = "h-9 rounded-lg border border-border bg-background px-2.5 text-sm";

function ServiceCard({ name, s }: { name: string; s: Service | undefined }) {
  const ok = s?.ok;
  return (
    <div className="surface-card flex items-center gap-3 p-4">
      <span
        aria-hidden
        className={`h-3 w-3 rounded-full ${s?.last_beat ? (ok ? "bg-emerald-500" : "bg-red-500") : "bg-muted-foreground/40"}`}
      />
      <div>
        <p className="text-sm font-semibold">
          {name}: {s?.last_beat ? (ok ? "running" : "not running") : "no report yet"}
        </p>
        <p className="text-xs text-muted-foreground">
          {s?.last_beat ? `last report ${when(s.last_beat)}` : "starts reporting after deploy"}
          {s?.info ? ` · ${s.info}` : ""}
        </p>
      </div>
    </div>
  );
}

function LogsPage() {
  const [minLevel, setMinLevel] = useState("INFO");
  const [component, setComponent] = useState("");
  const [period, setPeriod] = useState("24h");
  const [q, setQ] = useState("");
  const [search, setSearch] = useState("");
  const [jobId, setJobId] = useState("");
  const [accountId, setAccountId] = useState("");
  const [batchId, setBatchId] = useState("");
  const [open, setOpen] = useState<number | null>(null);

  const health = useQuery({
    queryKey: ["dv-logs-health"],
    queryFn: () => dvRequest<Health>("/api/dv-logs?view=health"),
    refetchInterval: 30000,
  });
  const params = () => {
    const p = new URLSearchParams({ min_level: minLevel, limit: "100" });
    if (component) p.set("component", component);
    if (search) p.set("q", search);
    if (jobId.trim()) p.set("job_id", jobId.trim());
    if (accountId.trim()) p.set("account_id", accountId.trim());
    if (batchId.trim()) p.set("batch_id", batchId.trim());
    const hours = PERIODS.find((x) => x.id === period)?.hours ?? 0;
    if (hours) p.set("since", new Date(Date.now() - hours * 3600_000).toISOString());
    return p;
  };
  const logs = useInfiniteQuery({
    queryKey: ["dv-logs", minLevel, component, period, search, jobId, accountId, batchId],
    initialPageParam: 0,
    queryFn: ({ pageParam }) => {
      const p = params();
      if (pageParam) p.set("before_id", String(pageParam));
      return dvRequest<{ items: LogRow[]; next_before_id: number | null }>(
        `/api/dv-logs?${p.toString()}`,
      );
    },
    getNextPageParam: (last) => last.next_before_id ?? undefined,
    refetchInterval: 60000,
  });
  const rows = logs.data?.pages.flatMap((p) => p.items) ?? [];
  const h = health.data;
  const filterBy = (fn: () => void) => {
    fn();
    setOpen(null);
  };

  return (
    <AppShell
      title="Document Verification"
      subtitle="Engine logs, service status and recent problems (kept 90 days)"
      actions={
        <RefreshButton
          isFetching={logs.isFetching || health.isFetching}
          onRefresh={() => {
            void logs.refetch();
            void health.refetch();
          }}
        />
      }
    >
      <VerificationTabs active="logs" />

      <div className="grid gap-4 md:grid-cols-2">
        <ServiceCard name="Scheduler" s={h?.services.scheduler} />
        <ServiceCard name="Worker" s={h?.services.worker} />
      </div>
      <div className="mt-4 grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
        <StatCard
          label="Checks running"
          value={String(h?.active_jobs ?? "—")}
          hint={`${h?.queue ?? "?"} waiting in the queue · ${h?.stuck_jobs ?? 0} without progress`}
          tone={h?.stuck_jobs ? "primary" : "default"}
        />
        <StatCard
          label="Failed (24 h)"
          value={String(h?.last_24h.failed ?? "—")}
          hint={`of ${h?.last_24h.finished ?? 0} finished · ${h?.last_24h.recovered ?? 0} recovered`}
          tone={h?.last_24h.failed ? "primary" : "default"}
        />
        <StatCard
          label="Errors (24 h)"
          value={String(h?.last_24h.errors ?? "—")}
          hint={`${h?.last_24h.warnings ?? 0} warnings · click to show`}
          onClick={() => filterBy(() => setMinLevel(minLevel === "ERROR" ? "INFO" : "ERROR"))}
          active={minLevel === "ERROR"}
        />
        <StatCard
          label="WorkDrive throttled (24 h)"
          value={String(h?.last_24h.workdrive_throttled ?? "—")}
          hint={
            h?.alerts_to.length
              ? `Alerts to ${h.alerts_to.join(", ")}`
              : "No ALERT_EMAILS set: alerts only logged"
          }
        />
      </div>

      <div className="surface-card mt-5 flex flex-wrap items-end gap-2.5 p-3">
        <label className="text-sm">
          <span className="block text-xs font-semibold text-muted-foreground">Level</span>
          <select
            value={minLevel}
            onChange={(e) => filterBy(() => setMinLevel(e.target.value))}
            className={field}
          >
            <option value="INFO">All</option>
            <option value="WARNING">Warnings and errors</option>
            <option value="ERROR">Errors only</option>
          </select>
        </label>
        <label className="text-sm">
          <span className="block text-xs font-semibold text-muted-foreground">Service</span>
          <select
            value={component}
            onChange={(e) => filterBy(() => setComponent(e.target.value))}
            className={field}
          >
            <option value="">All</option>
            <option value="worker">Worker</option>
            <option value="scheduler">Scheduler</option>
            <option value="api">API</option>
          </select>
        </label>
        <label className="text-sm">
          <span className="block text-xs font-semibold text-muted-foreground">Time</span>
          <select
            value={period}
            onChange={(e) => filterBy(() => setPeriod(e.target.value))}
            className={field}
          >
            {PERIODS.map((p) => (
              <option key={p.id} value={p.id}>
                {p.label}
              </option>
            ))}
          </select>
        </label>
        <form
          className="flex flex-1 gap-2"
          onSubmit={(e) => {
            e.preventDefault();
            filterBy(() => setSearch(q.trim()));
          }}
        >
          <label className="flex-1 text-sm">
            <span className="block text-xs font-semibold text-muted-foreground">Search</span>
            <input
              value={q}
              onChange={(e) => setQ(e.target.value)}
              placeholder="Text, event (e.g. JOB_FAILED), job or account id…"
              className={`${field} w-full min-w-[220px]`}
            />
          </label>
          <button
            type="submit"
            className="h-9 self-end rounded-lg bg-primary px-4 text-sm font-semibold text-primary-foreground"
          >
            Search
          </button>
        </form>
      </div>
      {jobId || accountId || batchId || search ? (
        <div className="mt-2 flex flex-wrap gap-2 text-xs">
          {[
            ["Job", jobId, () => setJobId("")],
            ["Account", accountId, () => setAccountId("")],
            ["Batch", batchId, () => setBatchId("")],
            ["Text", search, () => setSearch("")],
          ]
            .filter(([, v]) => v)
            .map(([label, v, clear]) => (
              <button
                key={label as string}
                type="button"
                onClick={() => filterBy(clear as () => void)}
                className="rounded-full bg-primary/10 px-2.5 py-1 font-semibold text-primary"
              >
                {label as string}: {v as string} ×
              </button>
            ))}
        </div>
      ) : null}

      <div className="mt-5">
        <Panel
          title="Log"
          description={`${rows.length} line(s) shown · newest first · click a line for details`}
        >
          {logs.error ? (
            <p className="px-4 py-6 text-sm text-red-700">
              Logs could not be loaded: {(logs.error as Error).message}
            </p>
          ) : logs.isLoading ? (
            <p className="px-4 py-6 text-sm text-muted-foreground">Loading…</p>
          ) : !rows.length ? (
            <p className="px-4 py-6 text-sm text-muted-foreground">No log lines for this filter.</p>
          ) : (
            <ul className="divide-y divide-border text-sm">
              {rows.map((r) => (
                <li key={r.id}>
                  <button
                    type="button"
                    onClick={() => setOpen(open === r.id ? null : r.id)}
                    className="flex w-full items-start gap-3 px-4 py-2 text-left hover:bg-muted/50"
                  >
                    <span className="w-36 shrink-0 text-xs tabular-nums text-muted-foreground">
                      {when(r.at)}
                    </span>
                    <span
                      className={`shrink-0 rounded px-1.5 py-0.5 text-[11px] font-semibold ${LEVEL_TONE[r.level] ?? LEVEL_TONE["INFO"]}`}
                    >
                      {r.level}
                    </span>
                    <span className="w-20 shrink-0 text-xs text-muted-foreground">
                      {r.component}
                    </span>
                    <span className="min-w-0 flex-1 break-words">
                      {r.event ? (
                        <span className="mr-1.5 font-mono text-xs font-semibold">{r.event}</span>
                      ) : null}
                      {r.message}
                    </span>
                  </button>
                  {open === r.id ? (
                    <div className="space-y-2 bg-muted/30 px-4 py-3 text-xs">
                      <div className="flex flex-wrap gap-3">
                        <span>Logger: {r.logger}</span>
                        {r.job_id ? (
                          <button
                            type="button"
                            className="font-semibold text-primary hover:underline"
                            onClick={() => filterBy(() => setJobId(r.job_id || ""))}
                          >
                            All lines of job {r.job_id.slice(0, 8)}
                          </button>
                        ) : null}
                        {r.account_id ? (
                          <button
                            type="button"
                            className="font-semibold text-primary hover:underline"
                            onClick={() => filterBy(() => setAccountId(r.account_id || ""))}
                          >
                            All lines of account {r.account_id}
                          </button>
                        ) : null}
                        {r.batch_id ? (
                          <Link
                            to="/verification/batches/$batchId"
                            params={{ batchId: r.batch_id }}
                            className="font-semibold text-primary hover:underline"
                          >
                            Open batch
                          </Link>
                        ) : null}
                      </div>
                      {r.details?.exception ? (
                        <pre className="max-h-64 overflow-auto whitespace-pre-wrap rounded bg-background p-2 font-mono text-[11px]">
                          {r.details.exception}
                        </pre>
                      ) : null}
                    </div>
                  ) : null}
                </li>
              ))}
            </ul>
          )}
          {logs.hasNextPage ? (
            <div className="border-t border-border px-4 py-3">
              <button
                type="button"
                disabled={logs.isFetchingNextPage}
                onClick={() => void logs.fetchNextPage()}
                className="rounded-lg border border-border px-3 py-1.5 text-sm font-semibold hover:bg-muted disabled:opacity-50"
              >
                {logs.isFetchingNextPage ? "Loading…" : "Load older lines"}
              </button>
            </div>
          ) : null}
        </Panel>
      </div>
    </AppShell>
  );
}
