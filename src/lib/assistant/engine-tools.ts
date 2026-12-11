// AI assistant: tools that read the reminder engine on the backend (wave4.reminders = core). Read-only.
import { z } from "zod";
import { coreFetch } from "@/lib/core-client";
import { registerAction } from "./registry";

type Row = Record<string, unknown>;
const s = (v: unknown) => (v == null ? "" : String(v));

async function core<T>(path: string): Promise<T> {
  const res = await coreFetch(path, { method: "GET", actor: "assistant", timeoutMs: 30_000 });
  if (!res.ok)
    throw new Error(`The reminder engine answered ${res.status} for ${path.split("?")[0]}`);
  return (await res.json()) as T;
}

const manilaToday = () => new Date(Date.now() + 8 * 3600000).toISOString().slice(0, 10);
const DATE = z
  .string()
  .regex(/^\d{4}-\d{2}-\d{2}$/)
  .optional();

/** workflow_health on the engine: is sending locked, is the scheduler running, and the engine's open alerts. */
export async function engineHealth() {
  const [status, open] = await Promise.all([
    core<{
      outbound_enabled?: boolean;
      blocked?: boolean;
      blocked_by?: string[];
      scheduler?: { enabled?: boolean; last_runs?: Record<string, string | null> };
    }>("/v1/engine/status"),
    core<{ items?: Row[] }>("/v1/engine/alerts?status=open"),
  ]);
  const items = (open.items ?? []).map((a) => ({
    severity: s(a["severity"]),
    title: s(a["title"]),
    detail: s(a["detail"]).slice(0, 400),
    affected: s(a["affected"]),
    what_to_do: s(a["suggested_fix"]),
    last_seen: s(a["last_seen"]),
    times_seen: Number(a["occurrences"]) || 0,
  }));
  const reasons = status.blocked_by ?? [];
  return {
    data: {
      sending: {
        locked: status.blocked === true,
        reasons,
        note: reasons.includes("OUTBOUND_LOCKED")
          ? "Sending is locked (OUTBOUND_ENABLED=false): the engine plans texts and calls but sends nothing."
          : undefined,
      },
      scheduler: {
        on: status.scheduler?.enabled === true,
        last_runs: status.scheduler?.last_runs ?? {},
      },
      open_problems: items.length,
      open: items,
      note: items.length ? undefined : "No open problems.",
    },
    summary: `workflow_health (engine): ${items.length} open${status.blocked ? ", sending locked" : ""}`,
  };
}

const WHY: Record<string, string> = {
  preference: "client's preferred day (Zoho Collection Schedule)",
  default: "Wednesday to Friday (no preferred day ahead)",
};

registerAction({
  id: "contact_plan",
  description:
    "This week's contact plan (Monday to Friday): which approved clients are due for a text and a call on each day, why that day (preferred day or the Wednesday-to-Friday default), and what happened so far (text and call status). Give `day` (YYYY-MM-DD) for one day, e.g. today; omit for the whole week. Also lists approved clients with no sending day left this week.",
  kind: "read",
  permission: "viewer",
  engine: "core",
  needsConfirmation: false,
  params: z.object({ day: DATE.describe("one day, YYYY-MM-DD (Manila); omit for the week") }),
  execute: async (a) => {
    const plan = await core<{
      week_start: string | null;
      days?: { date: string; clients?: Row[] }[];
      no_day_left?: Row[];
    }>("/v1/engine/plan");
    const days = (plan.days ?? [])
      .filter((d) => (a.day ? d.date === a.day : true))
      .filter((d) => (d.clients ?? []).length > 0)
      .map((d) => ({
        date: d.date,
        clients: (d.clients ?? []).map((c) => ({
          client: s(c["client"]),
          why: WHY[s(c["planned_by"])] ?? s(c["planned_by"]),
          text: s(c["text"]),
          call: s(c["call"]),
        })),
      }));
    return {
      data: {
        week_start: plan.week_start,
        today: manilaToday(),
        days,
        no_day_left: (plan.no_day_left ?? []).map((c) => s(c["client"])),
        note: days.length ? undefined : "No approved client is due on that day.",
      },
      summary: `contact_plan${a.day ? " " + a.day : ""}: ${days.reduce((t, d) => t + d.clients.length, 0)} clients`,
    };
  },
});

registerAction({
  id: "period_report",
  description:
    "Daily or weekly collections report from the reminder engine (only invoices Accounting approved count): approvals, texts sent / failed / fallback / delivered per channel, calls placed / picked up / not reached, replies, promises, escalations, amount collected, and per client. Weekly = Monday to Sunday (Manila) with the previous week for comparison. `date` = the day, or any day of the week; default today.",
  kind: "read",
  permission: "viewer",
  engine: "core",
  needsConfirmation: false,
  params: z.object({
    period: z.enum(["daily", "weekly"]),
    date: DATE.describe("YYYY-MM-DD (Manila); default today"),
    with_clients: z.boolean().optional().describe("include the per-client rows (max 40)"),
  }),
  execute: async (a) => {
    const day = a.date ?? manilaToday();
    if (a.period === "daily") {
      const r = await core<{ date: string; summary: Row; clients?: Row[] }>(
        `/v1/reports/daily?date=${day}`,
      );
      return {
        data: {
          period: "daily",
          date: r.date,
          summary: r.summary,
          clients: (r.clients ?? []).length,
          ...(a.with_clients ? { client_rows: (r.clients ?? []).slice(0, 40) } : {}),
        },
        summary: `period_report daily ${r.date}`,
      };
    }
    const r = await core<{
      week_start: string;
      week_end: string;
      summary: Row;
      previous?: Row;
      days?: { date: string; summary: Row }[];
      clients?: Row[];
    }>(`/v1/reports/weekly?week=${day}`);
    return {
      data: {
        period: "weekly",
        week_start: r.week_start,
        week_end: r.week_end,
        summary: r.summary,
        previous_week: r.previous,
        by_day: (r.days ?? []).map((d) => ({ date: d.date, summary: d.summary })),
        clients: (r.clients ?? []).length,
        ...(a.with_clients ? { client_rows: (r.clients ?? []).slice(0, 40) } : {}),
      },
      summary: `period_report weekly ${r.week_start}`,
    };
  },
});

export const ENGINE_TOOLS_READY = true;
