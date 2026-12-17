import { useState, type ReactNode } from "react";
import { getHandlerName } from "@/lib/handler-name";
import { plural } from "@/lib/inbox-format";
import { createFileRoute, redirect } from "@tanstack/react-router";
import { SkeletonRows } from "@/components/collections/Skeleton";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Panel, StatCard } from "@/components/collections/Bits";

// System notifications now live in the Escalations module, in their own tab (kept apart from customer
// escalations). This address stays as a redirect so old links keep working.
export const Route = createFileRoute("/notifications")({
  beforeLoad: () => {
    throw redirect({ href: "/escalations?tab=system" });
  },
});

const when = (v: string) =>
  v
    ? new Date(v).toLocaleString("en-PH", {
        month: "short",
        day: "numeric",
        year: "numeric",
        hour: "numeric",
        minute: "2-digit",
      })
    : "";

// ---- live alerts from the backend ---------------------------------------------------------------------------------

interface Alert {
  id: number;
  key: string;
  severity: "urgent" | "warning" | "info";
  category: string;
  title: string;
  detail: string;
  affected: string;
  suggested_fix: string;
  first_seen: string | null;
  last_seen: string | null;
  occurrences: number;
  resolved_at: string | null;
  resolved_by?: string;
}
type View = "open" | "resolved";
const SEVERITY: Record<Alert["severity"], { label: string; tone: string }> = {
  urgent: { label: "Urgent", tone: "bg-danger-soft text-danger-strong" },
  warning: { label: "Warning", tone: "bg-warning-soft text-warning-strong" },
  info: { label: "Info", tone: "bg-muted text-foreground" },
};
const CATEGORY: Record<string, string> = {
  health: "System health",
  close_out: "Week close-out",
  weekly_report: "Weekly report",
  promises: "Payment promises",
  silence: "Unanswered texts",
  bounces: "Bounced emails",
  callback: "Callback",
  ai: "AI replies",
};

/**
 * System notifications: what the backend's own checks found (an SMS phone offline, a provider key or token refused,
 * Viber credit empty, failed or stuck sends, a job failing) plus its weekly notices. A problem clears itself once
 * fixed; AR can also resolve one by hand. The n8n-era notices stay under History.
 */
export function NotificationsContent() {
  const qc = useQueryClient();
  const [view, setView] = useState<View>("open");
  const [busy, setBusy] = useState<number | null>(null);
  const [err, setErr] = useState("");
  const load = (status: "open" | "resolved") => async () => {
    const r = await fetch(`/api/engine?view=alerts&status=${status}`);
    if (!r.ok) throw new Error("The alerts could not be loaded.");
    const j = (await r.json()) as { configured?: boolean; items?: Alert[] };
    return j.items ?? [];
  };
  const open = useQuery({
    queryKey: ["engine-alerts", "open"],
    queryFn: load("open"),
    refetchInterval: 120000,
    refetchOnWindowFocus: true,
  });
  const resolved = useQuery({
    queryKey: ["engine-alerts", "resolved"],
    queryFn: load("resolved"),
    enabled: view === "resolved",
  });
  const list = view === "resolved" ? resolved : open;
  const items = list.data ?? [];
  const count = (sev: Alert["severity"]) =>
    (open.data ?? []).filter((a) => a.severity === sev).length;

  async function resolve(a: Alert) {
    setBusy(a.id);
    setErr("");
    try {
      const r = await fetch("/api/engine", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ action: "resolve-alert", id: a.id, who: getHandlerName() }),
      });
      if (!r.ok) throw new Error("Could not resolve it. Try again.");
      await qc.invalidateQueries();
    } catch (e) {
      setErr(e instanceof Error ? e.message : "Could not resolve it.");
    } finally {
      setBusy(null);
    }
  }

  const tabs: [View, string][] = [
    ["open", `Open${open.data ? ` (${open.data.length})` : ""}`],
    ["resolved", "Resolved"],
  ];
  return (
    <div className="space-y-4">
      <div className="grid gap-3 sm:grid-cols-3">
        <StatCard
          label="Urgent"
          value={open.data ? String(count("urgent")) : "…"}
          hint="needs someone now"
        />
        <StatCard
          label="Warnings"
          value={open.data ? String(count("warning")) : "…"}
          hint="check today"
        />
        <StatCard
          label="Notices"
          value={open.data ? String(count("info")) : "…"}
          hint="for information"
        />
      </div>
      <div role="tablist" aria-label="System notifications" className="flex flex-wrap gap-1.5">
        {tabs.map(([id, label]) => (
          <button
            key={id}
            type="button"
            role="tab"
            aria-selected={view === id}
            onClick={() => setView(id)}
            className={`rounded-full px-3 py-1 text-xs font-semibold ${view === id ? "bg-primary text-primary-foreground" : "bg-muted text-muted-foreground"}`}
          >
            {label}
          </button>
        ))}
      </div>
      <Panel
        title={view === "open" ? "Open alerts" : "Resolved alerts"}
        description={
          view === "open"
            ? "SMS phone checked every 30 minutes, everything else once a day; a problem clears itself at the next check after it is fixed"
            : "Cleared by the checks or by a person"
        }
      >
        {err ? <p className="px-4 pt-3 text-sm text-destructive">{err}</p> : null}
        {list.isLoading ? (
          <div className="p-4">
            <SkeletonRows />
          </div>
        ) : list.error ? (
          <p className="p-4 text-sm text-destructive">The alerts could not be loaded.</p>
        ) : items.length === 0 ? (
          <p className="p-4 text-sm text-muted-foreground">
            {view === "open"
              ? "Nothing needs attention. All checks passed."
              : "No resolved alerts yet."}
          </p>
        ) : (
          <ul className="divide-y divide-border">
            {items.map((a) => (
              <li key={a.id} className="px-4 py-3 text-sm">
                <div className="flex flex-wrap items-start justify-between gap-2">
                  <div className="min-w-0">
                    <div className="flex flex-wrap items-center gap-1.5 text-xs">
                      <span
                        className={`rounded-full px-2 py-0.5 font-semibold ${SEVERITY[a.severity]?.tone ?? ""}`}
                      >
                        {SEVERITY[a.severity]?.label ?? a.severity}
                      </span>
                      <span className="text-muted-foreground">
                        {CATEGORY[a.category] ?? a.category}
                      </span>
                    </div>
                    <p className="mt-1 font-semibold">{a.title}</p>
                    {a.detail ? (
                      <p className="mt-0.5 whitespace-pre-wrap text-muted-foreground">{a.detail}</p>
                    ) : null}
                    {a.affected ? <Line label="Affected">{a.affected}</Line> : null}
                    {a.suggested_fix ? <Line label="How to fix">{a.suggested_fix}</Line> : null}
                    <p className="mt-1 text-xs text-muted-foreground">
                      First seen {when(a.first_seen ?? "")} · last seen {when(a.last_seen ?? "")}
                      {a.occurrences > 1 ? ` · seen ${plural(a.occurrences, "time")}` : ""}
                      {a.resolved_at
                        ? ` · Resolved by ${a.resolved_by || "the system check"}, ${when(a.resolved_at)}`
                        : ""}
                    </p>
                  </div>
                  {view === "open" ? (
                    <button
                      type="button"
                      disabled={busy === a.id}
                      onClick={() => resolve(a)}
                      className="h-8 shrink-0 rounded-lg border border-border px-3 text-xs font-semibold hover:bg-muted disabled:opacity-50"
                    >
                      Resolve
                    </button>
                  ) : null}
                </div>
              </li>
            ))}
          </ul>
        )}
      </Panel>
    </div>
  );
}

function Line({ label, children }: { label: string; children: ReactNode }) {
  return (
    <p className="mt-1">
      <span className="font-semibold">{label}: </span>
      {children}
    </p>
  );
}
