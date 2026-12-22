import { createFileRoute } from "@tanstack/react-router";
import { useQuery } from "@tanstack/react-query";
import type { ReactNode } from "react";
import { AppShell } from "@/components/AppShell";
import { RefreshButton } from "@/components/collections/Bits";
import { SkeletonRows } from "@/components/collections/Skeleton";
import { moduleName, scheduleNotice } from "@/lib/purchases-modules";
import {
  ago,
  gateRows,
  importText,
  manila,
  runKind,
  runModule,
  runProblem,
  scheduleText,
  sortModules,
  usedPercent,
  type SyncStatus,
} from "@/lib/purchases-status";

// Purchases > Sync status: what the Purchases service has copied from Zoho Books, how many Zoho calls were used
// today, how webhooks were saved, and the nightly / weekly runs. Read only; the same answer as the terminal's
// `python -m app.tools.sync status`, in one place.
export const Route = createFileRoute("/purchases/sync")({
  head: () => ({ meta: [{ title: "Sync status | Rare Global Food Finance Hub" }] }),
  component: SyncStatusPage,
});

type Answer = (SyncStatus & { configured?: true }) | { configured: false };

/** The proxy answers {configured: false} while the Finance Hub has no PURCHASES_URL / PURCHASES_API_KEY. */
async function loadStatus(): Promise<Answer> {
  const r = await fetch("/api/purchases?view=status");
  const body = (await r.json().catch(() => ({}))) as Partial<SyncStatus> & {
    error?: string;
    configured?: boolean;
  };
  if (!r.ok) throw new Error(body.error || "Purchases sync status could not be read");
  if (body.configured === false) return { configured: false };
  // Older or partial answers: every part is optional on this page.
  return {
    ...body,
    modules: body.modules ?? [],
    recent_runs: body.recent_runs ?? [],
    zoho_gate: body.zoho_gate ?? { configured: false },
  };
}

function SyncStatusPage() {
  const status = useQuery({
    queryKey: ["purchases", "status"],
    queryFn: loadStatus,
    refetchInterval: 60_000,
    retry: false,
  });
  const answer = status.data;
  if (answer && answer.configured === false)
    return (
      <AppShell title="Sync status" subtitle="Purchases: what has been copied from Zoho Books">
        <section className="surface-card p-6">
          <h2 className="text-base font-bold">The Purchases service is not connected yet</h2>
          <p className="mt-2 max-w-2xl text-sm text-muted-foreground">
            The Finance Hub needs PURCHASES_URL (http://rgf-purchases-prod-api:8000) and
            PURCHASES_API_KEY (the same value as SERVICE_API_KEY on rgf-purchases) in Dokploy &gt;
            Environment. Nothing else in the Finance Hub depends on it.
          </p>
        </section>
      </AppShell>
    );
  const d = answer;
  return (
    <AppShell
      title="Sync status"
      subtitle="Purchases: what has been copied from Zoho Books, and how many Zoho calls it used today"
      actions={<RefreshButton isFetching={status.isFetching} onRefresh={() => status.refetch()} />}
    >
      {status.error ? (
        <p role="alert" className="surface-card mb-4 px-4 py-3 text-sm text-destructive">
          {status.error.message}
        </p>
      ) : null}
      {!d ? (
        status.isLoading ? (
          <SkeletonRows rows={8} />
        ) : null
      ) : (
        <div className="space-y-5">
          <Notice d={d} />
          <div className="grid gap-4 lg:grid-cols-3">
            <ZohoCalls d={d} />
            <Webhooks d={d} />
            <Schedule d={d} />
          </div>
          <Modules d={d} />
          <Runs d={d} />
        </div>
      )}
    </AppShell>
  );
}

function Notice({ d }: { d: SyncStatus }) {
  const notice = scheduleNotice(d.schedule?.attention);
  const noOrgLimit = gateRows(d.zoho_gate.scopes).some(
    (s) => s.scope.startsWith("org:") && !s.day_limit,
  );
  if (!notice && !noOrgLimit && d.zoho_gate.reachable !== false) return null;
  return (
    <div className="space-y-2">
      {d.zoho_gate.configured && d.zoho_gate.reachable === false ? (
        <p className="rounded-lg border border-destructive/30 bg-destructive/10 px-4 py-2.5 text-sm text-destructive">
          The shared Zoho gate cannot be reached, so Purchases makes no Zoho calls:{" "}
          {d.zoho_gate.error}
        </p>
      ) : null}
      {notice ? (
        <p
          className={`rounded-lg border px-4 py-2.5 text-sm ${notice.tone === "danger" ? "border-destructive/30 bg-destructive/10 text-destructive" : "border-warning/40 bg-warning-soft text-warning-strong"}`}
        >
          {notice.text}
        </p>
      ) : null}
      {noOrgLimit ? (
        <p className="rounded-lg border border-warning/40 bg-warning-soft px-4 py-2.5 text-sm text-warning-strong">
          No daily limit is set for the whole Zoho organisation, so imports and scheduled pulls are
          not paused at 85% of Zoho&apos;s limit. Add your Zoho Books plan&apos;s daily limit to the
          gate (zoho_limits).
        </p>
      ) : null}
    </div>
  );
}

function Card({ title, children }: { title: string; children: ReactNode }) {
  return (
    <section className="surface-card p-4">
      <h2 className="text-[11px] font-semibold uppercase tracking-wider text-muted-foreground">
        {title}
      </h2>
      <div className="mt-3">{children}</div>
    </section>
  );
}

function ZohoCalls({ d }: { d: SyncStatus }) {
  if (!d.zoho_gate.configured)
    return (
      <Card title="Zoho calls today">
        <p className="text-sm text-muted-foreground">The shared gate is not set (ZOHO_GATE_URL).</p>
      </Card>
    );
  const rows = gateRows(d.zoho_gate.scopes);
  return (
    <Card title="Zoho calls today">
      {rows.length === 0 ? (
        <p className="text-sm text-muted-foreground">No calls yet today.</p>
      ) : null}
      <ul className="space-y-3">
        {rows.map((r) => {
          const pct = usedPercent(r.today, r.day_limit);
          return (
            <li key={r.scope}>
              <div className="flex items-baseline justify-between gap-2 text-sm">
                <span className="font-medium">{r.label}</span>
                <span className="tabular-nums">
                  {r.today.toLocaleString()}
                  {r.day_limit ? (
                    <span className="text-muted-foreground"> / {r.day_limit.toLocaleString()}</span>
                  ) : (
                    <span className="text-muted-foreground"> (no limit set)</span>
                  )}
                </span>
              </div>
              {pct !== null ? (
                <div
                  className="mt-1 h-1.5 overflow-hidden rounded-full bg-muted"
                  role="meter"
                  aria-valuenow={pct}
                  aria-valuemin={0}
                  aria-valuemax={100}
                  aria-label={`${r.label}: ${pct}% of today's limit`}
                >
                  <div
                    className={`h-full rounded-full ${pct >= 85 ? "bg-destructive" : pct >= 60 ? "bg-warning" : "bg-success"}`}
                    style={{ width: `${pct}%` }}
                  />
                </div>
              ) : null}
            </li>
          );
        })}
      </ul>
      <p className="mt-3 text-xs text-muted-foreground">Counts reset at midnight, Manila time.</p>
    </Card>
  );
}

function Stat({
  label,
  value,
  tone,
}: {
  label: string;
  value: ReactNode;
  tone?: string | undefined;
}) {
  return (
    <div className="flex items-baseline justify-between gap-2 text-sm">
      <span className="text-muted-foreground">{label}</span>
      <span className={`font-semibold tabular-nums ${tone ?? ""}`}>{value}</span>
    </div>
  );
}

function Webhooks({ d }: { d: SyncStatus }) {
  const w = d.webhooks_today;
  return (
    <Card title="Webhooks today">
      {!w ? (
        <p className="text-sm text-muted-foreground">—</p>
      ) : (
        <div className="space-y-1.5">
          <Stat label="Received from Zoho" value={w.received} />
          <Stat
            label="Saved as Zoho sent them (no call)"
            value={w.saved_from_webhook}
            tone="text-success"
          />
          <Stat label="Read from Zoho (1 call each)" value={w.read_from_zoho} />
          <Stat label="Waiting" value={w.waiting} />
          <Stat label="Failed" value={w.failed} tone={w.failed ? "text-destructive" : undefined} />
          <p className="pt-1 text-xs text-muted-foreground">
            Last webhook: {manila(w.last_received_at)} ({ago(w.last_received_at)})
          </p>
        </div>
      )}
    </Card>
  );
}

function Schedule({ d }: { d: SyncStatus }) {
  return (
    <Card title="Nightly and weekly runs">
      <p className="text-sm">{scheduleText(d.schedule)}</p>
      <p className="mt-2 text-xs text-muted-foreground">
        The nightly catch-up saves what a webhook missed (last 45 days). The weekly check also marks
        records deleted in Zoho. Both stop if today&apos;s Zoho budget is used up, and continue from
        where they stopped.
      </p>
    </Card>
  );
}

const TH =
  "px-3 py-2 text-left text-[11px] font-semibold uppercase tracking-wide text-muted-foreground";
const TD = "px-3 py-2 align-top";

function Modules({ d }: { d: SyncStatus }) {
  return (
    <section className="surface-card overflow-hidden">
      <h2 className="border-b border-border px-4 py-3 text-sm font-bold">Copied from Zoho Books</h2>
      <div className="overflow-x-auto">
        <table className="w-full text-[13px]">
          <thead>
            <tr className="border-b border-border">
              <th className={TH}>Module</th>
              <th className={`${TH} text-right`}>Records</th>
              <th className={TH}>Import</th>
              <th className={TH}>Last change in Zoho</th>
              <th className={TH}>Last nightly</th>
              <th className={TH}>Last weekly check</th>
              <th className={TH}>Problem</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-border">
            {sortModules(d.modules).map((m) => (
              <tr key={m.module}>
                <td className={`${TD} font-medium`}>{moduleName(m.module)}</td>
                <td className={`${TD} text-right tabular-nums`}>
                  {m.records.toLocaleString()}
                  {m.deleted_in_zoho ? (
                    <span className="block text-[11px] text-muted-foreground">
                      {m.deleted_in_zoho} deleted in Zoho
                    </span>
                  ) : null}
                </td>
                <td className={TD}>
                  <span className={importTone(m.import_status)}>{importText({ ...m })}</span>
                  {m.stopped_run ? (
                    <span className="block text-[11px] text-muted-foreground">
                      {runKind(m.stopped_run.kind)} continues at page {m.stopped_run.next_page}
                    </span>
                  ) : null}
                </td>
                <td className={TD}>{manila(m.last_modified_seen)}</td>
                <td className={TD}>{ago(m.last_pull_at)}</td>
                <td className={TD}>{ago(m.last_weekly_check_at)}</td>
                <td className={`${TD} max-w-[280px] break-words text-destructive`}>
                  {m.last_error ?? ""}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </section>
  );
}

function importTone(s: string): string {
  if (s === "done") return "text-success";
  if (s === "failed") return "text-destructive";
  if (s === "paused" || s === "running") return "text-warning-strong";
  return "text-muted-foreground";
}

function Runs({ d }: { d: SyncStatus }) {
  return (
    <section className="surface-card overflow-hidden">
      <h2 className="border-b border-border px-4 py-3 text-sm font-bold">Recent runs</h2>
      {d.recent_runs.length === 0 ? (
        <p className="p-4 text-sm text-muted-foreground">No imports or scheduled runs yet.</p>
      ) : (
        <div className="overflow-x-auto">
          <table className="w-full text-[13px]">
            <thead>
              <tr className="border-b border-border">
                <th className={TH}>Started</th>
                <th className={TH}>Run</th>
                <th className={TH}>Module</th>
                <th className={TH}>Status</th>
                <th className={`${TH} text-right`}>Zoho calls</th>
                <th className={`${TH} text-right`}>New</th>
                <th className={`${TH} text-right`}>Updated</th>
                <th className={`${TH} text-right`}>Unchanged</th>
                <th className={`${TH} text-right`}>Deleted</th>
                <th className={TH}>Problem</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-border">
              {d.recent_runs.map((r, i) => (
                <tr key={`${r.started_at}-${i}`}>
                  <td className={`${TD} whitespace-nowrap`}>{manila(r.started_at)}</td>
                  <td className={TD}>{runKind(r.kind)}</td>
                  <td className={TD}>{runModule(r.module)}</td>
                  <td className={`${TD} capitalize ${importTone(r.status)}`}>{r.status}</td>
                  <td className={`${TD} text-right tabular-nums`}>{r.calls_used}</td>
                  <td className={`${TD} text-right tabular-nums`}>{r.created}</td>
                  <td className={`${TD} text-right tabular-nums`}>{r.updated}</td>
                  <td className={`${TD} text-right tabular-nums`}>{r.unchanged}</td>
                  <td className={`${TD} text-right tabular-nums`}>{r.deleted}</td>
                  <td className={`${TD} max-w-[280px] break-words text-muted-foreground`}>
                    {runProblem(r) ?? ""}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </section>
  );
}
