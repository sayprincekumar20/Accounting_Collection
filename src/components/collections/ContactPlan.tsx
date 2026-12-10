import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { Panel } from "@/components/collections/Bits";
import { plannedDayLabel } from "@/lib/planned-day";

// Queue > This week's contact plan (Prince, 10 Dec 2026): for each day Monday to Friday, the approved clients due that day
// (their preferred day, or Wednesday to Friday) and what happened to their text and call so far.

interface PlanClient {
  client: string;
  group_key: string;
  planned_by: string;
  text: string;
  call: string;
}
interface PlanDay {
  date: string;
  texts: number;
  calls: number;
  clients: PlanClient[];
}
interface Plan {
  week_start: string | null;
  days: PlanDay[];
  no_day_left: { client: string; group_key: string }[];
  error?: string;
}

const DONE_TEXT = new Set(["SENT", "DELIVERED", "LOCKED"]);
const outcome = (status: string, kind: "text" | "call") => {
  const s = status.toUpperCase();
  if (!s) return "—";
  if (kind === "text") return DONE_TEXT.has(s) ? "Sent" : s === "FAILED" ? "Failed" : "Waiting";
  if (s === "LOCKED") return "Picked up";
  if (s === "CALL_NOT_REACHED") return "Not reached";
  if (s === "CALLING") return "Calling";
  return "Waiting";
};
const tone = (label: string) =>
  label === "Sent" || label === "Picked up"
    ? "text-success"
    : label === "Failed" || label === "Not reached"
      ? "text-destructive"
      : "text-muted-foreground";

export function ContactPlan() {
  const { data, isLoading, error } = useQuery({
    queryKey: ["engine-plan"],
    queryFn: async () => {
      const r = await fetch("/api/engine?view=plan");
      const j = (await r.json().catch(() => ({}))) as Plan;
      if (!r.ok) throw new Error(j.error || `Failed (${r.status})`);
      return j;
    },
    refetchInterval: 120000,
  });
  const [open, setOpen] = useState<string | null>(null);
  const days = data?.days ?? [];
  return (
    <Panel
      title="This week's contact plan"
      description="Who is due for a text and a call on each day (Monday to Friday): the client's preferred day from Zoho, otherwise Wednesday to Friday. Updates as texts and calls go out."
    >
      {isLoading ? (
        <p className="px-4 py-4 text-sm text-muted-foreground">Loading the plan…</p>
      ) : error ? (
        <p className="px-4 py-4 text-sm text-destructive">{(error as Error).message}</p>
      ) : !days.length ? (
        <p className="px-4 py-4 text-sm text-muted-foreground">No plan yet for this week.</p>
      ) : (
        <div className="space-y-3 px-4 py-3">
          <div className="grid grid-cols-2 gap-2 sm:grid-cols-5">
            {days.map((d) => {
              const label = plannedDayLabel(d.date, "default").day;
              const sent = d.clients.filter((c) => outcome(c.text, "text") === "Sent").length;
              return (
                <button
                  key={d.date}
                  type="button"
                  onClick={() => setOpen(open === d.date ? null : d.date)}
                  className={`rounded-xl border px-3 py-2 text-left ${open === d.date ? "border-primary bg-primary/5" : "border-border hover:bg-muted"}`}
                >
                  <p className="text-[11px] font-semibold uppercase tracking-wide text-muted-foreground">
                    {label}
                  </p>
                  <p className="text-sm font-semibold">
                    {d.clients.length} client{d.clients.length === 1 ? "" : "s"}
                  </p>
                  <p className="text-[11px] text-muted-foreground">
                    {d.texts} texts · {d.calls} calls · {sent} sent
                  </p>
                </button>
              );
            })}
          </div>
          {data?.no_day_left.length ? (
            <p className="text-xs text-warning">
              {data.no_day_left.length} approved client
              {data.no_day_left.length === 1 ? "" : "s"} with no sending day left this week:{" "}
              {data.no_day_left.map((c) => c.client).join(", ")}.
            </p>
          ) : null}
          {open ? (
            <div className="overflow-x-auto rounded-xl border border-border">
              <table className="w-full min-w-[560px] text-sm">
                <thead>
                  <tr className="border-b border-border text-left text-[11px] uppercase tracking-wider text-muted-foreground">
                    <th className="px-3 py-2 font-semibold">Client</th>
                    <th className="px-3 py-2 font-semibold">Why this day</th>
                    <th className="px-3 py-2 font-semibold">Text</th>
                    <th className="px-3 py-2 font-semibold">Call</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-border">
                  {(days.find((d) => d.date === open)?.clients ?? []).map((c) => {
                    const t = outcome(c.text, "text");
                    const k = outcome(c.call, "call");
                    return (
                      <tr key={c.group_key}>
                        <td className="px-3 py-2 font-semibold">{c.client}</td>
                        <td className="px-3 py-2 text-xs">
                          {plannedDayLabel(open, c.planned_by).why}
                        </td>
                        <td className={`px-3 py-2 text-xs font-semibold ${tone(t)}`}>{t}</td>
                        <td className={`px-3 py-2 text-xs font-semibold ${tone(k)}`}>{k}</td>
                      </tr>
                    );
                  })}
                  {!(days.find((d) => d.date === open)?.clients ?? []).length ? (
                    <tr>
                      <td
                        colSpan={4}
                        className="px-3 py-4 text-center text-xs text-muted-foreground"
                      >
                        Nobody is planned for this day.
                      </td>
                    </tr>
                  ) : null}
                </tbody>
              </table>
            </div>
          ) : null}
        </div>
      )}
    </Panel>
  );
}
