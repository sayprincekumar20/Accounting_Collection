// SERVER-ONLY. The dashboard's data tables, all served by the backend (n8n is retired). Each table keeps the id it
// had in n8n only as a name the pages already use; nothing here calls n8n.
//
// Hardening for production volume (500+ clients):
//  1. Short in-memory cache (per server process). The same tables are read by several routes on every page load;
//     caching them for CACHE_TTL_MS turns many backend calls per page into a few. Concurrent requests for the same
//     table share one in-flight fetch.
//  2. Up to STALE_MAX_MS old, a cached table is returned at once and refreshed in the background.
import { manilaToday, withLiveStatus } from "./live-status";
import { withSelectionRestored } from "./invoice-selection";
import { coreFetch } from "./core-client";

const CACHE_TTL_MS = 120_000; // fresh for 2 minutes
const STALE_MAX_MS = 10 * 60_000;

export interface DataTableResult<T> {
  rows: T[];
  truncated: boolean;
}

/** Optional: only rows whose `dateColumn` is within the last `sinceDays` days (pages that need recent activity only). */
export interface TableQuery {
  sinceDays?: number | undefined;
  dateColumn?: string | undefined;
}

/** The 'recent rows' query used by the dashboard (last 60 days by timestamp). */
export const RECENT_60_DAYS: TableQuery = { sinceDays: 60, dateColumn: "timestamp" };

type Row = Record<string, unknown>;
type CacheEntry = { at: number; value: DataTableResult<unknown> };
const cache = new Map<string, CacheEntry>();
const inFlight = new Map<string, Promise<DataTableResult<unknown>>>();
const keyOf = (dataTableId: string, q: TableQuery = {}) =>
  q.sinceDays ? `${dataTableId}|since:${q.sinceDays}:${q.dateColumn ?? "timestamp"}` : dataTableId;

const CLIENTS_TABLE_ID = "rJpqXxmxhqJnlLrJ";
const APPROVALS_TABLE_ID = "3IvKKI4AwrBlDeOo";
const QUEUE_TABLE_ID = "LixqhIFzsJKk3dll";
const HEALTH_TABLE_ID = "vu4Ar3YK7tj0VaKy";
const RETRIES_TABLE_ID = "OgCEYfz7eGjS3dPz"; // n8n's voice retry queue: retired (Grace's follow-ups replace it)
// Tables the backend serves as rows under /v1/compat/tables/<name>.
const COMPAT_TABLES: Record<string, string> = {
  "2WtfkEaHiBSzgItW": "conversations",
  ANfkZZDIrDuC4RjK: "escalations",
  JyGFOqTqI3QXHJbb: "promise_history",
  a32Z5oGcNi0xzefb: "message_logs",
  BVGj7FvvvVsg1QxY: "daily_run_logs",
  bqDZYdPyb3JaFAsM: "call_reports",
  "5N8DS9rNc7blMkfd": "approval_batches",
  "6YWtxR7cYbBfgkYS": "weekly_remarks",
  mVW2GYHfpumghEeP: "email_bounces",
};

const str = (v: unknown) => (v == null ? "" : String(v));

/** One approval per company, the newest winning; `excluded_invoices` as the JSON text the pages read. */
export function latestApprovalPerCompany(approvals: Row[]): Row[] {
  const ms = (v: unknown) => new Date(str(v)).getTime() || 0;
  const best = new Map<string, Row>();
  for (const a of approvals) {
    const key = str(a["company_key"]) || str(a["client_id"]).split("___")[0]!.trim().toLowerCase();
    const row: Row = {
      ...a,
      excluded_invoices: Array.isArray(a["excluded_invoices"])
        ? JSON.stringify(a["excluded_invoices"])
        : (a["excluded_invoices"] ?? ""),
    };
    const other = best.get(key);
    if (!other || ms(a["approved_at"]) >= ms(other["approved_at"])) best.set(key, row);
  }
  return [...best.values()];
}

async function getJson<T>(path: string, timeoutMs = 60_000): Promise<T> {
  const res = await coreFetch(path, { method: "GET", actor: "dashboard", timeoutMs });
  if (!res.ok) throw new Error(`backend ${path} answered ${res.status}`);
  return (await res.json()) as T;
}

function recent(rows: Row[], q: TableQuery): Row[] {
  if (!q.sinceDays) return rows;
  const since = Date.now() - q.sinceDays * 86400000;
  const col = q.dateColumn ?? "timestamp";
  return rows.filter((r) => (new Date(String(r[col] ?? "")).getTime() || 0) >= since);
}

async function load(dataTableId: string, q: TableQuery): Promise<Row[]> {
  if (dataTableId === CLIENTS_TABLE_ID)
    return (await getJson<{ rows?: Row[] }>("/v1/clients/rows")).rows ?? [];
  if (dataTableId === APPROVALS_TABLE_ID)
    return latestApprovalPerCompany(
      (await getJson<{ approvals?: Row[] }>("/v1/approvals", 30_000)).approvals ?? [],
    );
  if (dataTableId === QUEUE_TABLE_ID)
    return (await getJson<{ queue?: Row[] }>("/v1/compat/queue", 30_000)).queue ?? [];
  if (dataTableId === HEALTH_TABLE_ID) {
    const read = async (status: "open" | "resolved") =>
      (
        (await getJson<{ items?: Row[] }>(`/v1/engine/alerts?status=${status}`, 30_000)).items ?? []
      ).map((a) => ({ ...a, status }));
    const [open, resolved] = await Promise.all([read("open"), read("resolved")]);
    return [...open, ...resolved];
  }
  if (dataTableId === RETRIES_TABLE_ID) return [];
  const name = COMPAT_TABLES[dataTableId];
  if (!name) throw new Error(`table ${dataTableId} is not served by the backend`);
  return recent((await getJson<{ rows?: Row[] }>(`/v1/compat/tables/${name}`)).rows ?? [], q);
}

function startLoad<T>(dataTableId: string, q: TableQuery): Promise<DataTableResult<T>> {
  const key = keyOf(dataTableId, q);
  const p = load(dataTableId, q)
    .then((rows) => {
      const value = { rows: rows as T[], truncated: false };
      cache.set(key, { at: Date.now(), value });
      return value;
    })
    .finally(() => inFlight.delete(key));
  inFlight.set(key, p as Promise<DataTableResult<unknown>>);
  return p;
}

async function fetchDataTableRaw<T>(
  dataTableId: string,
  opts: { fresh?: boolean } & TableQuery = {},
): Promise<DataTableResult<T>> {
  const q: TableQuery = { sinceDays: opts.sinceDays, dateColumn: opts.dateColumn };
  const key = keyOf(dataTableId, q);
  const pending = inFlight.get(key) as Promise<DataTableResult<T>> | undefined;
  if (!opts.fresh) {
    const hit = cache.get(key);
    if (hit && Date.now() - hit.at < CACHE_TTL_MS) return hit.value as DataTableResult<T>;
    if (hit && Date.now() - hit.at < STALE_MAX_MS) {
      if (!inFlight.get(key))
        void startLoad<T>(dataTableId, q).catch((err) =>
          console.error(`[tables] background refresh of ${key} failed:`, err),
        );
      return hit.value as DataTableResult<T>;
    }
  }
  if (pending) return pending;
  return startLoad<T>(dataTableId, q);
}

// Clients: invoice statuses and overdue/current totals as of TODAY (lib/live-status.ts), for every page.
const liveMemo = new WeakMap<object, { day: string; value: DataTableResult<unknown> }>();
function clientsAsOfToday<T>(result: DataTableResult<T>): DataTableResult<T> {
  const day = manilaToday();
  const hit = liveMemo.get(result);
  if (hit && hit.day === day) return hit.value as DataTableResult<T>;
  const value = {
    ...result,
    // Unticked invoices back in (full balance shown; `selection` = what is sent), then status as of today.
    rows: result.rows.map(
      (r) => withLiveStatus(withSelectionRestored(r as Record<string, unknown>), day) as T,
    ),
  };
  liveMemo.set(result, { day, value: value as DataTableResult<unknown> });
  return value;
}

/** Rows plus a `truncated` flag (always false: the backend answers whole). Pass fresh=true to bypass the cache. */
export async function fetchDataTable<T = Record<string, unknown>>(
  dataTableId: string,
  opts: { fresh?: boolean } & TableQuery = {},
): Promise<DataTableResult<T>> {
  const result = await fetchDataTableRaw<T>(dataTableId, opts);
  return dataTableId === CLIENTS_TABLE_ID ? clientsAsOfToday(result) : result;
}

/** Rows only. */
export async function fetchAllDataTableRows<T = Record<string, unknown>>(
  dataTableId: string,
  opts: { fresh?: boolean } & TableQuery = {},
): Promise<T[]> {
  return (await fetchDataTable<T>(dataTableId, opts)).rows;
}

/** Response headers that surface truncation to anyone inspecting the API. */
export function truncationHeaders(...results: { truncated: boolean }[]): Record<string, string> {
  return results.some((r) => r.truncated) ? { "X-Data-Truncated": "true" } : {};
}

/** Forget the cached rows of one table, so the next read shows a change made elsewhere. */
export function clearDataTableCache(dataTableId: string): void {
  for (const key of [...cache.keys()]) if (key.includes(dataTableId)) cache.delete(key);
}
