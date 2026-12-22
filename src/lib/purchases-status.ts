// Purchases > Sync status: the answer of the Purchases service's GET /v1/purchases/sync/status, and the small pure
// helpers that turn it into plain words. Unit-tested in tests/purchases-status.test.ts.

import { moduleName, type ScheduleAttention } from "./purchases-modules";

export interface ModuleStatus {
  module: string;
  import_status: string;
  import_next_page?: number | null;
  records: number;
  deleted_in_zoho?: number;
  last_modified_seen?: string | null;
  last_pull_at?: string | null;
  last_weekly_check_at?: string | null;
  stopped_run?: { kind: string; next_page: number } | null;
  last_error?: string | null;
}

export interface GateScope {
  scope: string;
  this_minute: number;
  today: number;
  day_limit: number | null;
}

export interface SyncRunRow {
  kind: string;
  module: string | null;
  status: string;
  started_at: string | null;
  finished_at: string | null;
  calls_used: number;
  created: number;
  updated: number;
  unchanged: number;
  deleted: number;
  errors: { error?: string; budget?: boolean }[];
}

export interface SyncStatus {
  schedule?: {
    enabled: boolean;
    nightly_hour: number;
    weekly_day: number;
    attention: ScheduleAttention[];
  };
  webhooks_today?: {
    received: number;
    saved_from_webhook: number;
    read_from_zoho: number;
    waiting: number;
    failed: number;
    last_received_at: string | null;
  };
  modules: ModuleStatus[];
  events?: Record<string, number>;
  recent_runs: SyncRunRow[];
  zoho_gate: { configured: boolean; reachable?: boolean; error?: string; scopes?: GateScope[] };
}

/** Who a gate scope is: "Collections", "Purchases", "Whole Zoho organisation". Order: organisation first. */
export function gateRows(scopes: GateScope[] | undefined): (GateScope & { label: string })[] {
  const label = (s: string) => {
    if (s.startsWith("org:")) return "Whole Zoho organisation";
    const svc = s.split(":").pop() ?? s;
    if (svc === "core") return "Collections (rgf-core)";
    if (svc === "purchases") return "Purchases";
    return svc;
  };
  const order = (s: string) => (s.startsWith("org:") ? 0 : s.endsWith(":core") ? 1 : 2);
  return [...(scopes ?? [])]
    .sort((a, b) => order(a.scope) - order(b.scope))
    .map((s) => ({ ...s, label: label(s.scope) }));
}

/** Share of the day's limit used, 0-100, or null without a limit. */
export function usedPercent(today: number, limit: number | null): number | null {
  if (!limit || limit <= 0) return null;
  return Math.min(100, Math.round((today / limit) * 100));
}

/** The import column in plain words. */
export function importText(m: ModuleStatus): string {
  switch (m.import_status) {
    case "done":
      return "Imported";
    case "paused":
      return m.import_next_page ? `Paused, continues at page ${m.import_next_page}` : "Paused";
    case "running":
      return "Running";
    case "failed":
      return m.import_next_page ? `Failed at page ${m.import_next_page}` : "Failed";
    default:
      return "Not started";
  }
}

const WEEKDAYS = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"];

/** "Nightly at 2:00 AM, weekly check on Sunday (Manila time)" or "Off". */
export function scheduleText(s: SyncStatus["schedule"]): string {
  if (!s?.enabled) return "Off (SCHEDULE_ENABLED is not set)";
  const h = s.nightly_hour % 24;
  const clock = `${h % 12 === 0 ? 12 : h % 12}:00 ${h < 12 ? "AM" : "PM"}`;
  return `Nightly at ${clock}, weekly check on ${WEEKDAYS[s.weekly_day] ?? "?"} (Manila time)`;
}

/** "5 min ago", "3 h ago", "2 days ago", "—". */
export function ago(iso: string | null | undefined, now: Date = new Date()): string {
  if (!iso) return "—";
  const ms = now.getTime() - new Date(iso).getTime();
  if (Number.isNaN(ms)) return "—";
  const min = Math.max(0, Math.round(ms / 60000));
  if (min < 1) return "just now";
  if (min < 60) return `${min} min ago`;
  const h = Math.round(min / 60);
  if (h < 48) return `${h} h ago`;
  return `${Math.round(h / 24)} days ago`;
}

/** Manila date and time, e.g. "22 Dec 2026, 2:05 PM". */
export function manila(iso: string | null | undefined): string {
  if (!iso) return "—";
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return "—";
  return d.toLocaleString("en-GB", {
    timeZone: "Asia/Manila",
    day: "numeric",
    month: "short",
    year: "numeric",
    hour: "numeric",
    minute: "2-digit",
    hour12: true,
  });
}

const KIND: Record<string, string> = {
  import: "Import",
  nightly: "Nightly catch-up",
  weekly: "Weekly check",
};

export function runKind(kind: string): string {
  return KIND[kind] ?? kind;
}

export function runModule(module: string | null): string {
  return module ? moduleName(module) : "—";
}

/** The run's first error in plain words, budget pauses called what they are. */
export function runProblem(r: SyncRunRow): string | null {
  const e = r.errors?.[r.errors.length - 1];
  if (!e?.error) return null;
  if (e.budget) return "Paused: Zoho budget for today used up";
  return e.error;
}

/** Order of the modules on the page: reference lists first, then Zoho's Purchases menu order. */
export const STATUS_ORDER = [
  "accounts",
  "taxes",
  "payment_terms",
  "currencies",
  "items",
  "vendors",
  "expenses",
  "recurring_expenses",
  "purchase_orders",
  "purchase_receives",
  "bills",
  "recurring_bills",
  "vendor_payments",
  "vendor_credits",
];

export function sortModules(ms: ModuleStatus[]): ModuleStatus[] {
  const at = (m: string) => {
    const i = STATUS_ORDER.indexOf(m);
    return i < 0 ? 99 : i;
  };
  return [...ms].sort((a, b) => at(a.module) - at(b.module));
}
