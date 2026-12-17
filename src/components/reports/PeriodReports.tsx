import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { Download, Loader2 } from "lucide-react";
import { Panel } from "@/components/collections/Bits";
import type { Cell } from "@/lib/batch-report";
import type { PeriodClient, PeriodSummary } from "@/lib/period-report";
import { clientOutcome } from "@/lib/period-outcome";
import { downloadPeriodReport as download } from "@/lib/period-report-download";

// Reports > Daily report and Weekly report: what happened in one Manila day, or one Monday-to-Sunday week, from the
// backend only (approved clients, texts, calls, replies, promises, escalations, money collected on approved
// invoices), with each client's outcome and an Excel download.

type Kind = "daily" | "weekly";
const manilaToday = () => new Date(Date.now() + 8 * 3600000).toISOString().slice(0, 10);
const peso = (n: number) =>
  "PHP " + n.toLocaleString("en-PH", { minimumFractionDigits: 2, maximumFractionDigits: 2 });

function Figures({ s, prev }: { s: PeriodSummary; prev?: PeriodSummary | undefined }) {
  const items: [string, string, string?][] = [
    ["Approved", `${s.approvals.clients} clients · ${peso(s.approvals.amount)}`],
    ["Texts sent", `${s.texts.sent}${s.texts.failed ? ` · ${s.texts.failed} failed` : ""}`],
    ["Fallback used", String(s.texts.fallback)],
    ["Calls", `${s.calls.placed} · picked up ${s.calls.picked_up}`],
    ["Not reached", String(s.calls.not_reached)],
    ["Replies", String(s.replies.total)],
    ["Promises", String(s.promises)],
    ["Escalations", String(s.escalations.opened)],
    ["Collected", peso(s.collected.amount), "text-success"],
  ];
  return (
    <div className="grid grid-cols-2 gap-2 sm:grid-cols-3 lg:grid-cols-5">
      {items.map(([label, value, tone]) => (
        <div key={label} className="rounded-xl border border-border px-3 py-2">
          <p className="text-[11px] font-semibold uppercase tracking-wide text-muted-foreground">
            {label}
          </p>
          <p className={`text-sm font-semibold ${tone ?? ""}`}>{value}</p>
        </div>
      ))}
      {prev ? (
        <p className="col-span-full text-[11px] text-muted-foreground">
          Last week: {prev.texts.sent} texts, {prev.calls.placed} calls, {prev.promises} promises,
          collected {peso(prev.collected.amount)}.
        </p>
      ) : null}
    </div>
  );
}

const shortDay = (ymd: string) =>
  new Date(ymd + "T00:00:00Z").toLocaleDateString("en-US", {
    weekday: "short",
    month: "short",
    day: "numeric",
    timeZone: "UTC",
  });
const monthDay = (ymd: string) =>
  new Date(ymd + "T00:00:00Z").toLocaleDateString("en-US", {
    month: "short",
    day: "numeric",
    timeZone: "UTC",
  });

type Report = {
  summary?: PeriodSummary;
  previous?: PeriodSummary;
  week_start?: string;
  week_end?: string;
  days?: { date: string; summary: PeriodSummary }[];
  clients?: (PeriodClient & { key: string })[];
  error?: string;
};

/** The Daily report or the Weekly report (Monday to Sunday, Manila). */
export function PeriodReport({ kind }: { kind: Kind }) {
  const [date, setDate] = useState(manilaToday());
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState("");
  const [find, setFind] = useState("");
  const q = useQuery({
    queryKey: ["period-report", kind, date],
    queryFn: async () => {
      const r = await fetch(`/api/period-report?kind=${kind}&date=${date}`);
      const j = (await r.json().catch(() => ({}))) as Report;
      if (!r.ok || !j.summary) throw new Error(j.error || `Failed (${r.status})`);
      return j;
    },
    refetchInterval: 300000,
  });
  const needle = find.trim().toLowerCase();
  // The test account is listed like any client, marked "(test)" (Prince, 17 Dec).
  const clients = (q.data?.clients ?? []).filter(
    (c) => !needle || c.client.toLowerCase().includes(needle),
  );
  const weekly = kind === "weekly";
  return (
    <Panel
      title={weekly ? "Weekly report (Monday to Sunday)" : "Daily report"}
      description={
        weekly
          ? "One Monday-to-Sunday week (Manila time), compared with the week before: only invoices the AR team approved count."
          : "One day (Manila time): what the reminder engine did for the approved clients, and what came back."
      }
    >
      <div className="space-y-4 px-4 py-3">
        <div className="flex flex-wrap items-center gap-2">
          <input
            type="date"
            value={date}
            max={manilaToday()}
            onChange={(e) => e.target.value && setDate(e.target.value)}
            className="rounded-lg border border-border bg-background px-2 py-1 text-xs"
            aria-label={weekly ? "Any day of the week" : "Day"}
          />
          <span className="text-xs text-muted-foreground">
            {weekly
              ? q.data?.week_start && q.data.week_end
                ? `Week of ${monthDay(q.data.week_start)} – ${monthDay(q.data.week_end)}`
                : "Pick any day of the week"
              : shortDay(date)}
          </span>
          <button
            type="button"
            disabled={busy}
            onClick={async () => {
              setBusy(true);
              setErr("");
              try {
                await download(kind, date);
              } catch (e) {
                setErr(e instanceof Error ? e.message : "Download failed");
              } finally {
                setBusy(false);
              }
            }}
            className="ml-auto inline-flex items-center gap-1 rounded-lg bg-primary px-3 py-1 text-xs font-semibold text-primary-foreground disabled:opacity-60"
          >
            {busy ? <Loader2 className="h-3 w-3 animate-spin" /> : <Download className="h-3 w-3" />}
            Download Excel
          </button>
        </div>
        {err ? <p className="text-xs text-destructive">{err}</p> : null}
        {q.isLoading ? (
          <p className="text-sm text-muted-foreground">Loading…</p>
        ) : q.error ? (
          <p className="text-sm text-destructive">{(q.error as Error).message}</p>
        ) : q.data?.summary ? (
          <>
            <Figures s={q.data.summary} prev={weekly ? q.data.previous : undefined} />
            {weekly && q.data.days?.length ? <DayByDay days={q.data.days} /> : null}
            <div>
              <div className="mb-2 flex items-center justify-between gap-2">
                <p className="text-xs font-bold uppercase tracking-wide text-muted-foreground">
                  Clients ({clients.length})
                </p>
                <input
                  value={find}
                  onChange={(e) => setFind(e.target.value)}
                  placeholder="Find a client…"
                  className="h-8 w-56 rounded-lg border border-border bg-background px-2.5 text-xs"
                />
              </div>
              <ClientTable clients={clients} />
            </div>
          </>
        ) : null}
      </div>
    </Panel>
  );
}

function DayByDay({ days }: { days: { date: string; summary: PeriodSummary }[] }) {
  return (
    <div className="overflow-x-auto">
      <table className="w-full min-w-[640px] text-xs">
        <thead className="text-left text-[10px] uppercase tracking-wide text-muted-foreground">
          <tr>
            {["Day", "Texts", "Calls", "Answered", "Replies", "Promises", "Collected"].map((h) => (
              <th key={h} className="px-2 py-1.5 font-semibold">
                {h}
              </th>
            ))}
          </tr>
        </thead>
        <tbody className="divide-y divide-border tabular-nums">
          {days.map((d) => (
            <tr key={d.date}>
              <td className="px-2 py-1.5 font-semibold">{shortDay(d.date)}</td>
              <td className="px-2 py-1.5">{d.summary.texts.sent}</td>
              <td className="px-2 py-1.5">{d.summary.calls.placed}</td>
              <td className="px-2 py-1.5">{d.summary.calls.picked_up}</td>
              <td className="px-2 py-1.5">{d.summary.replies.total}</td>
              <td className="px-2 py-1.5">{d.summary.promises}</td>
              <td className="px-2 py-1.5">{peso(d.summary.collected.amount)}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function ClientTable({ clients }: { clients: PeriodClient[] }) {
  if (!clients.length)
    return <p className="py-3 text-sm text-muted-foreground">No client in this period.</p>;
  return (
    <div className="overflow-x-auto">
      <table className="w-full min-w-[760px] text-xs">
        <thead className="bg-muted/50 text-left text-[10px] uppercase tracking-wide text-muted-foreground">
          <tr>
            {["Client", "Texts", "Calls", "Replies", "Outcome"].map((h) => (
              <th key={h} className="px-3 py-2 font-semibold">
                {h}
              </th>
            ))}
          </tr>
        </thead>
        <tbody className="divide-y divide-border">
          {clients.map((c) => (
            <tr key={c.client}>
              <td className="px-3 py-2 font-semibold">
                {c.test_account ? `${c.client} (test)` : c.client}
              </td>
              <td className="px-3 py-2">
                {c.texts_sent} sent{c.texts_failed ? ` · ${c.texts_failed} failed` : ""}
                {c.fallback ? " · fallback" : ""}
              </td>
              <td className="px-3 py-2">
                {c.calls}
                {c.picked_up ? " · answered" : c.not_reached ? " · not reached" : ""}
              </td>
              <td className="px-3 py-2">{c.replies}</td>
              <td className="px-3 py-2 font-semibold">{clientOutcome(c)}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
