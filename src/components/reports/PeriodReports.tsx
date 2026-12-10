import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { Download, Loader2 } from "lucide-react";
import { Panel } from "@/components/collections/Bits";
import type { Cell } from "@/lib/batch-report";
import type { PeriodSummary } from "@/lib/period-report";

// Reports > Daily and weekly: what happened in one Manila day, or one Monday-Sunday week, from the backend only
// (approved clients, texts, calls, replies, promises, escalations, money collected on approved invoices).

type Kind = "daily" | "weekly";
const manilaToday = () => new Date(Date.now() + 8 * 3600000).toISOString().slice(0, 10);
const peso = (n: number) =>
  "PHP " + n.toLocaleString("en-PH", { minimumFractionDigits: 2, maximumFractionDigits: 2 });

async function download(kind: Kind, date: string) {
  const r = await fetch(`/api/period-report?kind=${kind}&date=${date}&format=xlsx`);
  const j = (await r.json().catch(() => ({}))) as {
    file_name?: string;
    sheets?: {
      name: string;
      rows: Cell[][];
      headerRow: number;
      boldRows: number;
      widths: number[];
    }[];
    error?: string;
  };
  if (!r.ok || !j.sheets) throw new Error(j.error || `Download failed (${r.status})`);
  const { buildXlsx } = await import("@/lib/xlsx-writer");
  const bytes = buildXlsx(j.sheets);
  const url = URL.createObjectURL(
    new Blob([bytes.slice().buffer as ArrayBuffer], {
      type: "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    }),
  );
  const a = document.createElement("a");
  a.href = url;
  a.download = j.file_name || "Report.xlsx";
  document.body.appendChild(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 5000);
}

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

export function PeriodReports() {
  const [kind, setKind] = useState<Kind>("daily");
  const [date, setDate] = useState(manilaToday());
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState("");
  const q = useQuery({
    queryKey: ["period-report", kind, date],
    queryFn: async () => {
      const r = await fetch(`/api/period-report?kind=${kind}&date=${date}`);
      const j = (await r.json().catch(() => ({}))) as {
        summary?: PeriodSummary;
        previous?: PeriodSummary;
        week_start?: string;
        week_end?: string;
        error?: string;
      };
      if (!r.ok || !j.summary) throw new Error(j.error || `Failed (${r.status})`);
      return j;
    },
    refetchInterval: 300000,
  });
  const tab = (k: Kind, label: string) => (
    <button
      type="button"
      onClick={() => setKind(k)}
      className={`rounded-lg px-3 py-1 text-xs font-semibold ${kind === k ? "bg-primary text-primary-foreground" : "border border-border hover:bg-muted"}`}
    >
      {label}
    </button>
  );
  return (
    <Panel
      title="Daily and weekly reports"
      description="What happened in one day, or one Monday-to-Sunday week (Manila time), for the clients the AR team approved."
    >
      <div className="space-y-3 px-4 py-3">
        <div className="flex flex-wrap items-center gap-2">
          {tab("daily", "Daily")}
          {tab("weekly", "Weekly (Mon-Sun)")}
          <input
            type="date"
            value={date}
            max={manilaToday()}
            onChange={(e) => e.target.value && setDate(e.target.value)}
            className="rounded-lg border border-border bg-background px-2 py-1 text-xs"
            aria-label={kind === "daily" ? "Day" : "Any day of the week"}
          />
          {kind === "weekly" && q.data?.week_start ? (
            <span className="text-xs text-muted-foreground">
              Week {q.data.week_start} to {q.data.week_end}
            </span>
          ) : null}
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
            className="ml-auto inline-flex items-center gap-1 rounded-lg border border-border px-3 py-1 text-xs font-semibold hover:bg-muted disabled:opacity-60"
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
          <Figures s={q.data.summary} prev={kind === "weekly" ? q.data.previous : undefined} />
        ) : null}
      </div>
    </Panel>
  );
}
