import { createFileRoute } from "@tanstack/react-router";
import { SkeletonBlock } from "@/components/collections/Skeleton";
import { useQuery } from "@tanstack/react-query";
import { downloadCsv } from "@/lib/csv";
import { AppShell } from "@/components/AppShell";
import { BatchReports } from "@/components/reports/BatchReports";
import { PeriodReports } from "@/components/reports/PeriodReports";
import { Panel, RefreshButton } from "@/components/collections/Bits";
import { LogFilterBar } from "@/components/collections/LogFilters";
import { useLogFilters } from "@/lib/log-filters";

export const Route = createFileRoute("/reports")({
  head: () => ({
    meta: [
      { title: "Reports | Rare Global Food Collections" },
      {
        name: "description",
        content:
          "Daily, weekly and batch collection reports from the reminder engine, with Excel downloads.",
      },
      { property: "og:title", content: "Reports | Rare Global Food Collections" },
    ],
  }),
  component: ReportsPage,
});

interface Results {
  emails_sent: number;
  sms_sent: number;
  whatsapp_sent: number;
  calls_placed: number;
  calls_failed: number;
  retries: number;
  cliq_call_sends: number;
  client_replies: number;
  clients_replied: number;
  ai_replies: number;
  promises: number;
  escalations: number;
  not_reached?: number;
}
interface RunLog {
  run_date: string;
  run_timestamp: string;
  total_processed: number;
  total_outstanding: number;
  email_queued: number;
  sms_queued: number;
  viber_queued: number;
  voice_queued: number;
  skipped_cooldown: number;
  skipped_multibranch: number;
  skipped_salesperson: number;
  no_contact_count: number;
  no_contact_amount: number;
  no_contact_details: {
    parent_name?: string;
    branch_name?: string;
    amount?: number;
    invoices?: string;
  }[];
  email_only_count: number;
  email_only_amount: number;
  email_only_details: { client_name?: string; email?: string; amount?: number }[];
  recorded: { no_contact: boolean; email_only: boolean; sms: boolean; voice: boolean };
  results: Results;
}

function peso(v: number) {
  return (
    "PHP " +
    Number(v || 0).toLocaleString("en-PH", { minimumFractionDigits: 2, maximumFractionDigits: 2 })
  );
}
function runLabel(v: string) {
  const d = new Date(`${v}T00:00:00+08:00`);
  return isNaN(d.getTime())
    ? v
    : d.toLocaleDateString("en-PH", {
        weekday: "short",
        month: "short",
        day: "numeric",
        year: "numeric",
      });
}
function inRange(runDate: string, range: string) {
  if (range === "all") return true;
  const t = new Date(`${runDate}T00:00:00+08:00`).getTime();
  const now = Date.now();
  if (range === "today") return now - t < 86400000 && now >= t;
  return now - t <= (range === "7d" ? 7 : 30) * 86400000;
}

interface CallReport {
  id: string;
  as_of: string;
  created_at: string;
  requested_by: string;
  source: string;
  client_count: number;
  invoice_count: number;
  total: number;
  overdue: number;
  current: number;
  sheet_url: string;
  xlsx_url: string;
}

function useCallReports() {
  return useQuery({
    queryKey: ["call-reports"],
    queryFn: async () => {
      const r = await fetch("/api/call-reports");
      if (!r.ok) throw new Error("Reports fetch failed");
      const d = await r.json();
      return (d.reports ?? []) as CallReport[];
    },
    refetchInterval: 14400000,
  });
}

function useRunLogs() {
  return useQuery({
    queryKey: ["daily-run-logs"],
    queryFn: async () => {
      const r = await fetch("/api/daily-run-logs");
      if (!r.ok) throw new Error("Run logs fetch failed");
      const d = await r.json();
      return (d.runs ?? []) as RunLog[];
    },
    refetchInterval: 14400000, // 4 hours -- see the refresh button for on-demand updates
  });
}

const notRecorded = (
  <span className="text-muted-foreground" title="Not recorded by this run (added later)">
    —
  </span>
);

function ReportsPage() {
  const { data, isLoading, isFetching, error, refetch } = useRunLogs();
  const { data: callReports, refetch: refetchReports } = useCallReports();
  const [filters, setFilters, clearFilters] = useLogFilters("reports");
  const all = data ?? [];
  const runs = all.filter((r) => inRange(r.run_date, filters.range));
  // Weekly AR report (25, source WEEKLY_RUN) of a run: the first one built on or after that run's date and
  // before the next run (reports store 'as of' as "November 06, 2026", so match on the creation time).
  const manilaDay = (iso: string) =>
    iso ? new Date(new Date(iso).getTime() + 8 * 3600000).toISOString().slice(0, 10) : "";
  const runDates = [...new Set(all.map((r) => String(r.run_date).slice(0, 10)))].sort();
  const weeklyReports = (callReports ?? [])
    .filter((rep) => String(rep.source || "").toUpperCase() === "WEEKLY_RUN")
    .sort((a, b) => String(a.created_at || "").localeCompare(String(b.created_at || "")));
  const weeklyReportFor = (runDate: string) => {
    const d = String(runDate).slice(0, 10);
    const next = runDates.find((x) => x > d);
    return weeklyReports.find((rep) => {
      const c = manilaDay(String(rep.created_at || ""));
      return c >= d && (!next || c < next);
    });
  };
  return (
    <AppShell
      title="Reports"
      subtitle="Daily, weekly and batch reports from the reminder engine · approved invoices only · live"
      actions={
        <RefreshButton
          isFetching={isFetching}
          onRefresh={() => {
            refetch();
            refetchReports();
          }}
        />
      }
    >
      <PeriodReports />
      <div className="mt-5">
        <BatchReports />
      </div>
      <h2 className="mt-8 text-xs font-bold uppercase tracking-[0.12em] text-muted-foreground">
        Archive
      </h2>
      <div className="mt-2">
        <LogFilterBar
          filters={filters}
          onChange={setFilters}
          onClear={clearFilters}
          shown={runs.length}
          total={all.length}
          hideStatus
          hideSource
          rangeLabel="Any run date"
          searchPlaceholder="Search the archive…"
        />
      </div>
      {isLoading ? <SkeletonBlock className="mt-4 h-48" /> : null}
      {error ? (
        <p className="mt-4 text-sm text-muted-foreground">
          The queue build archive could not be loaded right now. The reports above are not affected.
        </p>
      ) : null}
      <div className="mt-5">
        <Panel
          title="Queue builds (archive)"
          description="One row per weekly queue build of the reminder engine, plus the older n8n daily runs. For what happened in a week, use the weekly report above."
          action={
            <button
              type="button"
              onClick={() =>
                downloadCsv(
                  "daily-run-log",
                  [
                    "Run date",
                    "Clients",
                    "Outstanding",
                    "Email queued",
                    "SMS queued",
                    "Calls queued",
                    "Skipped 5+ branch",
                    "Skipped sales person",
                    "Skipped cooldown",
                    "No contact",
                    "No contact amount",
                    "Email only",
                    "Email only amount",
                    "Emails sent",
                    "SMS sent",
                    "Calls placed",
                    "Calls failed",
                    "Client replies",
                    "Promises",
                    "Escalated",
                    "Not reached",
                  ],
                  runs.map((r) => [
                    r.run_date,
                    r.total_processed,
                    r.total_outstanding,
                    r.email_queued,
                    r.sms_queued,
                    r.voice_queued,
                    r.skipped_multibranch,
                    r.skipped_salesperson,
                    r.skipped_cooldown,
                    r.no_contact_count,
                    r.no_contact_amount,
                    r.email_only_count,
                    r.email_only_amount,
                    r.results.emails_sent,
                    r.results.sms_sent,
                    r.results.calls_placed,
                    r.results.calls_failed,
                    r.results.client_replies,
                    r.results.promises,
                    r.results.escalations,
                    r.results.not_reached ?? 0,
                  ]),
                )
              }
              className="rounded-md border border-border px-2.5 py-1 text-xs font-semibold hover:bg-muted"
            >
              Export CSV
            </button>
          }
        >
          <div className="overflow-x-auto">
            <table className="w-full min-w-[1180px] text-sm">
              <thead>
                <tr className="border-b border-border text-left text-[11px] uppercase tracking-wider text-muted-foreground">
                  <th className="px-3 py-2.5 font-semibold">Run date</th>
                  <th className="px-3 py-2.5 text-right font-semibold">Clients</th>
                  <th className="px-3 py-2.5 text-right font-semibold">Outstanding</th>
                  <th className="px-3 py-2.5 text-right font-semibold">Email q.</th>
                  <th className="px-3 py-2.5 text-right font-semibold">SMS q.</th>
                  <th className="px-3 py-2.5 text-right font-semibold">Calls q.</th>
                  <th className="px-3 py-2.5 text-right font-semibold">5+ branch</th>
                  <th className="px-3 py-2.5 text-right font-semibold">Sales person</th>
                  <th className="px-3 py-2.5 text-right font-semibold">Cooldown</th>
                  <th className="px-3 py-2.5 text-right font-semibold">No contact</th>
                  <th className="px-3 py-2.5 text-right font-semibold">Email only</th>
                  <th className="px-3 py-2.5 text-right font-semibold">Sent</th>
                  <th className="px-3 py-2.5 text-right font-semibold">Calls</th>
                  <th className="px-3 py-2.5 text-right font-semibold">Replies</th>
                  <th className="px-3 py-2.5 text-right font-semibold">Promises</th>
                  <th className="px-3 py-2.5 text-right font-semibold">Escalated</th>
                  <th className="px-3 py-2.5 font-semibold">Report</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-border">
                {runs.map((r) => (
                  <tr key={r.run_date} className="tabular-nums hover:bg-muted/60">
                    <td className="px-3 py-3 font-semibold whitespace-nowrap">
                      {runLabel(r.run_date)}
                    </td>
                    <td className="px-3 py-3 text-right">{r.total_processed}</td>
                    <td className="px-3 py-3 text-right whitespace-nowrap">
                      {peso(r.total_outstanding)}
                    </td>
                    <td className="px-3 py-3 text-right">{r.email_queued}</td>
                    <td className="px-3 py-3 text-right">
                      {r.recorded.sms ? r.sms_queued : notRecorded}
                    </td>
                    <td className="px-3 py-3 text-right">
                      {r.recorded.voice ? r.voice_queued : notRecorded}
                    </td>
                    <td className="px-3 py-3 text-right">{r.skipped_multibranch}</td>
                    <td className="px-3 py-3 text-right">{r.skipped_salesperson}</td>
                    <td className="px-3 py-3 text-right">{r.skipped_cooldown}</td>
                    <td className="px-3 py-3 text-right whitespace-nowrap">
                      {r.recorded.no_contact
                        ? `${r.no_contact_count} · ${peso(r.no_contact_amount)}`
                        : notRecorded}
                    </td>
                    <td className="px-3 py-3 text-right whitespace-nowrap">
                      {r.recorded.email_only
                        ? `${r.email_only_count} · ${peso(r.email_only_amount)}`
                        : notRecorded}
                    </td>
                    <td className="px-3 py-3 text-right">
                      {r.results.emails_sent + r.results.sms_sent + r.results.whatsapp_sent}
                    </td>
                    <td className="px-3 py-3 text-right">{r.results.calls_placed}</td>
                    <td className="px-3 py-3 text-right">{r.results.client_replies}</td>
                    <td className="px-3 py-3 text-right">{r.results.promises}</td>
                    <td className="px-3 py-3 text-right">{r.results.escalations}</td>
                    <td className="px-3 py-3 whitespace-nowrap">
                      {(() => {
                        const rep = weeklyReportFor(r.run_date);
                        if (!rep) return <span className="text-muted-foreground">–</span>;
                        return (
                          <>
                            <a
                              href={rep.sheet_url}
                              target="_blank"
                              rel="noreferrer"
                              onClick={(e) => e.stopPropagation()}
                              className="font-semibold text-primary hover:underline"
                            >
                              Open
                            </a>
                            <span className="mx-2 text-muted-foreground">·</span>
                            <a
                              href={rep.xlsx_url}
                              target="_blank"
                              rel="noreferrer"
                              onClick={(e) => e.stopPropagation()}
                              className="font-semibold text-primary hover:underline"
                            >
                              Download (Excel)
                            </a>
                          </>
                        );
                      })()}
                    </td>
                  </tr>
                ))}
                {!isLoading && runs.length === 0 ? (
                  <tr>
                    <td
                      colSpan={17}
                      className="px-4 py-8 text-center text-sm text-muted-foreground"
                    >
                      No runs in this period.
                    </td>
                  </tr>
                ) : null}
              </tbody>
            </table>
          </div>
          <p className="px-4 py-2 text-[11px] text-muted-foreground">
            "q." = queued by the run. Sent, Calls, Replies, Promises and Escalated are live results
            for that run&apos;s cycle. "—" = not recorded by that run (the field was added later).
          </p>
        </Panel>
      </div>

      <div className="mt-6">
        <Panel
          title="AR reports (archive, n8n)"
          description="Older Google Sheet reports built by n8n before the switch to the reminder engine. New weekly AR reports are the Weekly download above. Open in Google Sheets or download as Excel (sign in with your @rareglobalfood.com Google account)."
        >
          {(callReports ?? []).length === 0 ? (
            <p className="px-4 py-6 text-sm text-muted-foreground">No older AR reports.</p>
          ) : (
            <div className="overflow-x-auto">
              <table className="w-full min-w-[860px] text-sm">
                <thead>
                  <tr className="border-b border-border text-left text-[11px] uppercase tracking-wider text-muted-foreground">
                    <th className="px-3 py-2.5 font-semibold">As of</th>
                    <th className="px-3 py-2.5 font-semibold">Requested by</th>
                    <th className="px-3 py-2.5 text-right font-semibold">Clients</th>
                    <th className="px-3 py-2.5 text-right font-semibold">Invoices</th>
                    <th className="px-3 py-2.5 text-right font-semibold">Total</th>
                    <th className="px-3 py-2.5 text-right font-semibold">Overdue</th>
                    <th className="px-3 py-2.5 text-right font-semibold">Current</th>
                    <th className="px-3 py-2.5 font-semibold">Report</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-border tabular-nums">
                  {(callReports ?? []).slice(0, 20).map((r) => (
                    <tr key={r.id}>
                      <td className="px-3 py-2.5 whitespace-nowrap font-semibold">
                        {runLabel(r.as_of)}
                        <span className="block text-[11px] font-normal text-muted-foreground">
                          {r.created_at
                            ? new Date(r.created_at).toLocaleTimeString("en-PH", {
                                hour: "numeric",
                                minute: "2-digit",
                              })
                            : ""}
                        </span>
                      </td>
                      <td className="px-3 py-2.5">{r.requested_by || "—"}</td>
                      <td className="px-3 py-2.5 text-right">{r.client_count}</td>
                      <td className="px-3 py-2.5 text-right">{r.invoice_count}</td>
                      <td className="px-3 py-2.5 text-right whitespace-nowrap">{peso(r.total)}</td>
                      <td className="px-3 py-2.5 text-right whitespace-nowrap">
                        {peso(r.overdue)}
                      </td>
                      <td className="px-3 py-2.5 text-right whitespace-nowrap">
                        {peso(r.current)}
                      </td>
                      <td className="px-3 py-2.5 whitespace-nowrap">
                        <a
                          href={r.sheet_url}
                          target="_blank"
                          rel="noreferrer"
                          className="font-semibold text-primary hover:underline"
                        >
                          Open
                        </a>
                        <span className="mx-2 text-muted-foreground">·</span>
                        <a
                          href={r.xlsx_url}
                          target="_blank"
                          rel="noreferrer"
                          className="font-semibold text-primary hover:underline"
                        >
                          Download (Excel)
                        </a>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </Panel>
      </div>
    </AppShell>
  );
}
