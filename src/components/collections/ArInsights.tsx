import { useState } from "react";
import { SkeletonBlock } from "@/components/collections/Skeleton";
import { useQuery } from "@tanstack/react-query";
import {
  Bar,
  BarChart,
  CartesianGrid,
  Legend,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import { Panel } from "@/components/collections/Bits";
import { plural } from "@/lib/inbox-format";

// AR management summary on the Overview page (data: /api/insights).
interface Insights {
  today: string;
  aging: { bucket: string; amount: number; promised: number; invoices: number }[];
  pipeline: {
    this_week: { clients: number; amount: number };
    next_week: { clients: number; amount: number };
    kept: number;
    broken: number;
  };
  escalations: {
    type: string;
    open: number;
    in_progress: number;
    done: number;
    avg_open_hours: number;
    avg_resolve_hours?: number;
  }[];
  avg_resolve_hours?: number;
  funnel: FunnelStep[];
  top_overdue: {
    client_id: string;
    client_name: string;
    overdue: number;
    total: number;
    oldest_days: number;
    promised: boolean;
  }[];
}
export interface FunnelStep {
  step: string;
  clients: number;
  amount?: number;
  pct?: number;
  names?: string[];
}

/** What each step of the funnel means, in AR's words. */
const STEP_MEANING: Record<string, string> = {
  Approved: "approved by AR for this week",
  Texted: "got at least one text reminder (email, SMS, Viber or WhatsApp)",
  Replied: "wrote back by email, SMS, Viber or WhatsApp",
  Called: "Grace called at least once",
  Answered: "picked up Grace's call",
  Promised: "gave a date to pay",
};

/** This week's contact funnel: clients at each step, what they owe, their share of the approved clients and who they
 * are (click a step). Prince, 16 Dec. */
export function FunnelPanel({ funnel }: { funnel: FunnelStep[] }) {
  const [open, setOpen] = useState<string | null>(null);
  const max = Math.max(1, ...funnel.map((f) => f.clients));
  return (
    <Panel
      title="Contact funnel (this week, Monday to Sunday)"
      description="Weekly reminders only (manual contacts not counted) · since Monday 00:00 · click a step to see its clients"
    >
      <div className="space-y-3 p-4">
        {funnel.map((f) => (
          <div key={f.step}>
            <button
              type="button"
              aria-expanded={open === f.step}
              onClick={() => setOpen(open === f.step ? null : f.step)}
              className="flex w-full items-center gap-3 rounded-md text-left text-sm hover:bg-muted/50"
            >
              <span className="w-24 shrink-0 font-semibold">{f.step}</span>
              <span className="h-6 flex-1 overflow-hidden rounded-md bg-muted">
                <span
                  className="flex h-full items-center rounded-md bg-primary/80 px-2 text-xs font-semibold text-primary-foreground"
                  style={{ width: `${Math.max(6, (f.clients / max) * 100)}%` }}
                >
                  {f.clients}
                </span>
              </span>
            </button>
            <p className="mt-0.5 pl-[6.75rem] text-[11px] text-muted-foreground">
              {STEP_MEANING[f.step] ?? ""}
            </p>
            {f.amount !== undefined ? (
              <p className="pl-[6.75rem] text-[11px] font-semibold tabular-nums">
                {`${peso(f.amount)} approved · ${f.pct ?? 0}% of approved clients`}
              </p>
            ) : null}
            {open === f.step ? (
              <div className="mt-1 pl-[6.75rem] text-xs">
                {f.names && f.names.length ? (
                  <ul className="list-disc pl-4">
                    {f.names.map((n) => (
                      <li key={n}>{n}</li>
                    ))}
                  </ul>
                ) : (
                  <p className="text-muted-foreground">No client at this step yet.</p>
                )}
              </div>
            ) : null}
          </div>
        ))}
      </div>
    </Panel>
  );
}

// One money format on the Overview: PHP with centavos (Overview review, 16 Dec).
const peso = (v: number) =>
  "PHP " +
  Number(v || 0).toLocaleString("en-PH", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
const hoursText = (h: number) => (h >= 48 ? plural(Math.round(h / 24), "day") : `${h} h`);
const short = (v: number) =>
  v >= 1_000_000
    ? `${(v / 1_000_000).toFixed(1)}M`
    : v >= 1000
      ? `${Math.round(v / 1000)}K`
      : String(Math.round(v));

export function ArInsights({ filtered = false }: { filtered?: boolean } = {}) {
  const { data, isLoading, error } = useQuery({
    queryKey: ["insights"],
    queryFn: async () => {
      const r = await fetch("/api/insights");
      if (!r.ok) throw new Error("Fetch failed");
      return (await r.json()) as Insights;
    },
    refetchInterval: 300000,
  });
  if (isLoading)
    return (
      <div className="mt-5 grid gap-5 xl:grid-cols-2">
        <SkeletonBlock className="h-72" />
        <SkeletonBlock className="h-72" />
      </div>
    );
  if (error || !data)
    return <p className="mt-5 text-sm text-destructive">Could not load the AR summary.</p>;
  const chart = data.aging.map((a) => ({
    bucket: a.bucket,
    Promised: a.promised,
    "Not promised": Math.max(0, a.amount - a.promised),
    invoices: a.invoices,
  }));
  // No "Promised" series (and no legend for it) when no open balance is covered by a promise.
  const anyPromised = data.aging.some((a) => a.promised > 0);
  const keptRate =
    data.pipeline.kept + data.pipeline.broken
      ? Math.round((data.pipeline.kept / (data.pipeline.kept + data.pipeline.broken)) * 100)
      : null;
  const escTotalOpen = data.escalations.reduce((t, e) => t + e.open + e.in_progress, 0);
  return (
    <div className="mt-5 grid gap-5 xl:grid-cols-2">
      {filtered ? (
        <p className="text-xs text-muted-foreground xl:col-span-2">
          The charts below are for all clients, filters not applied.
        </p>
      ) : null}
      <Panel
        title="Aging"
        description={
          anyPromised
            ? "Open balance by days past due · green = covered by a payment promise"
            : "Open balance by days past due · no balance is covered by a payment promise"
        }
      >
        <div className="h-64 px-2 pb-2">
          <ResponsiveContainer width="100%" height="100%">
            <BarChart data={chart} margin={{ top: 8, right: 12, left: 0, bottom: 0 }}>
              <CartesianGrid strokeDasharray="3 3" vertical={false} />
              <XAxis dataKey="bucket" tick={{ fontSize: 11 }} />
              <YAxis tickFormatter={short} tick={{ fontSize: 11 }} width={48} />
              <Tooltip formatter={(v: number) => peso(v)} />
              <Legend wrapperStyle={{ fontSize: 11 }} />
              <Bar dataKey="Not promised" stackId="a" fill="hsl(0 72% 42%)" />
              {anyPromised ? <Bar dataKey="Promised" stackId="a" fill="hsl(142 55% 38%)" /> : null}
            </BarChart>
          </ResponsiveContainer>
        </div>
      </Panel>

      <Panel
        title="Promise pipeline"
        description="Payment commitments from clients (latest promise per client)"
      >
        <div className="grid gap-3 p-4 sm:grid-cols-3">
          <div className="rounded-xl border border-border p-3">
            <p className="text-[11px] font-semibold uppercase text-muted-foreground">
              Due this week
            </p>
            <p className="mt-1 text-xl font-bold">{peso(data.pipeline.this_week.amount)}</p>
            <p className="text-xs text-muted-foreground">
              {plural(data.pipeline.this_week.clients, "client")}
            </p>
          </div>
          <div className="rounded-xl border border-border p-3">
            <p className="text-[11px] font-semibold uppercase text-muted-foreground">
              Due next week
            </p>
            <p className="mt-1 text-xl font-bold">{peso(data.pipeline.next_week.amount)}</p>
            <p className="text-xs text-muted-foreground">
              {plural(data.pipeline.next_week.clients, "client")}
            </p>
          </div>
          <a href="/promises" className="rounded-xl border border-border p-3 hover:bg-muted">
            <p className="text-[11px] font-semibold uppercase text-muted-foreground">
              Kept (last 30 days)
            </p>
            <p className="mt-1 text-xl font-bold">{keptRate == null ? "–" : `${keptRate}%`}</p>
            <p className="text-xs text-muted-foreground">
              {data.pipeline.kept} kept ·{" "}
              <span className="text-destructive">{data.pipeline.broken} broken</span>
            </p>
          </a>
        </div>
      </Panel>

      <Panel
        title="Escalations by type"
        description={`${escTotalOpen} open or in progress${data.avg_resolve_hours ? ` · average time to resolve ${hoursText(data.avg_resolve_hours)}` : ""}`}
      >
        <div className="overflow-x-auto">
          <table className="w-full text-sm">
            <thead>
              <tr className="border-b border-border text-left text-[11px] uppercase tracking-wider text-muted-foreground">
                <th className="px-3 py-2">Type</th>
                <th className="px-3 py-2 text-right">Open</th>
                <th className="px-3 py-2 text-right">In progress</th>
                <th className="px-3 py-2 text-right">Done</th>
                <th className="px-3 py-2 text-right">Open for</th>
                <th className="px-3 py-2 text-right">Time to resolve</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-border">
              {data.escalations
                .filter((e) => e.open + e.in_progress + e.done > 0)
                .map((e) => (
                  <tr key={e.type}>
                    <td className="px-3 py-2">
                      <a href="/escalations?tab=worklist" className="font-semibold hover:underline">
                        {e.type}
                      </a>
                    </td>
                    <td
                      className={`px-3 py-2 text-right tabular-nums ${e.open ? "font-semibold text-destructive" : ""}`}
                    >
                      {e.open}
                    </td>
                    <td className="px-3 py-2 text-right tabular-nums">{e.in_progress}</td>
                    <td className="px-3 py-2 text-right tabular-nums text-muted-foreground">
                      {e.done}
                    </td>
                    <td
                      className={`px-3 py-2 text-right tabular-nums ${e.avg_open_hours >= 48 ? "font-semibold text-destructive" : ""}`}
                    >
                      {e.open + e.in_progress ? hoursText(e.avg_open_hours) : "–"}
                    </td>
                    <td className="px-3 py-2 text-right tabular-nums text-muted-foreground">
                      {e.done && e.avg_resolve_hours ? hoursText(e.avg_resolve_hours) : "–"}
                    </td>
                  </tr>
                ))}
            </tbody>
          </table>
        </div>
      </Panel>

      <FunnelPanel funnel={data.funnel} />

      <div className="xl:col-span-2">
        <Panel title="Top 10 overdue clients" description="Click a client to open its page">
          <div className="overflow-x-auto">
            <table className="w-full min-w-[640px] text-sm">
              <thead>
                <tr className="border-b border-border text-left text-[11px] uppercase tracking-wider text-muted-foreground">
                  <th className="px-3 py-2">Client</th>
                  <th className="px-3 py-2 text-right">Overdue</th>
                  <th className="px-3 py-2 text-right">Total</th>
                  <th className="px-3 py-2 text-right">Oldest overdue</th>
                  <th className="px-3 py-2">Promise</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-border">
                {data.top_overdue.map((c) => (
                  <tr key={c.client_id} className="hover:bg-muted/50">
                    <td className="px-3 py-2">
                      <a
                        href={`/clients/${encodeURIComponent(c.client_id)}`}
                        className="font-semibold hover:underline"
                      >
                        {c.client_name}
                      </a>
                    </td>
                    <td className="whitespace-nowrap px-3 py-2 text-right font-semibold tabular-nums text-destructive">
                      {peso(c.overdue)}
                    </td>
                    <td className="whitespace-nowrap px-3 py-2 text-right tabular-nums">
                      {peso(c.total)}
                    </td>
                    <td className="px-3 py-2 text-right tabular-nums">
                      {c.oldest_days ? plural(c.oldest_days, "day") : "–"}
                    </td>
                    <td className="px-3 py-2">
                      {c.promised ? (
                        <span className="rounded-full bg-success/12 px-2 py-0.5 text-[11px] font-semibold text-success">
                          Promised
                        </span>
                      ) : (
                        "–"
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </Panel>
      </div>
    </div>
  );
}
