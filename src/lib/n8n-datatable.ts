import { getEnv } from "@/lib/env";
import { manilaToday, withLiveStatus } from "./live-status";
import { withSelectionRestored } from "./invoice-selection";
import { coreFetch, switchMode } from "./core-client";
import { mergeApprovalRows, mergeClientRows } from "./client-merge";

// Direct calls to n8n's Data Table REST API (/api/v1/data-tables/{id}/rows),
// authenticated with a dedicated read-only N8N_API_KEY. This is a genuine
// REST read against n8n's own database -- it does NOT trigger a workflow
// execution, so it does not count against the n8n Cloud execution quota.
//
// Hardening for production volume (500+ clients):
//  1. Short in-memory cache (per server process). The same tables (clients,
//     promise_history, escalations) are read by 4-5 routes on every page load;
//     caching them for CACHE_TTL_MS turns ~20 sequential n8n calls per page into
//     a handful. Concurrent requests for the same table share one in-flight fetch.
//  2. One retry on transient n8n errors (429 / 5xx / network), so a single
//     hiccup no longer turns the whole route into a 500.
//  3. Truncation is never silent: if a table is larger than MAX_PAGES pages,
//     the result is flagged `truncated: true` and a warning is logged (visible
//     in the server logs). The monthly n8n archive workflow
//     (24_Monthly_Data_Archive) keeps the append-only tables far below this.

const N8N_BASE = "https://rareglobalfood.app.n8n.cloud";
const MAX_PAGE_LIMIT = 250; // n8n's own hard cap per request
const MAX_PAGES = 40; // 40 x 250 = 10,000 rows per table before we flag truncation
const CACHE_TTL_MS = 120_000; // fresh for 2 minutes
// After that, a cached table up to STALE_MAX_MS old is returned IMMEDIATELY while a fresh copy is
// fetched in the background (stale-while-revalidate): pages no longer wait for n8n when this server
// instance has seen the table recently. Writes from the dashboard clear the cache (see below).
const STALE_MAX_MS = 10 * 60_000;

export interface DataTableResult<T> {
  rows: T[];
  truncated: boolean;
}

type CacheEntry = { at: number; value: DataTableResult<unknown> };
const cache = new Map<string, CacheEntry>();
const inFlight = new Map<string, Promise<DataTableResult<unknown>>>();

async function fetchPage(url: string, apiKey: string): Promise<Response> {
  for (let attempt = 0; attempt < 2; attempt++) {
    try {
      const res = await fetch(url, { headers: { "X-N8N-API-KEY": apiKey } });
      if ((res.status === 429 || res.status >= 500) && attempt === 0) {
        await new Promise((r) => setTimeout(r, 400));
        continue;
      }
      return res;
    } catch (err) {
      if (attempt === 0) {
        await new Promise((r) => setTimeout(r, 400));
        continue;
      }
      throw err;
    }
  }
  throw new Error("unreachable");
}

/** Optional: only rows whose `dateColumn` is within the last `sinceDays` days (pages that need recent activity only). */
export interface TableQuery {
  sinceDays?: number | undefined;
  dateColumn?: string | undefined;
}
const keyOf = (dataTableId: string, q: TableQuery = {}) =>
  q.sinceDays ? `${dataTableId}|since:${q.sinceDays}:${q.dateColumn ?? "timestamp"}` : dataTableId;
// Tables whose API rejected the server-side filter: filtered on our side instead.
const noServerFilter = new Set<string>();
const SERVER_FILTER_ENABLED = false;

async function loadTable<T>(dataTableId: string, q: TableQuery = {}): Promise<DataTableResult<T>> {
  const apiKey = await getEnv("N8N_API_KEY");
  if (!apiKey) throw new Error("N8N_API_KEY is not configured");

  const rows: T[] = [];
  let cursor: string | undefined;
  let truncated = false;
  const column = q.dateColumn ?? "timestamp";
  const sinceIso = q.sinceDays ? new Date(Date.now() - q.sinceDays * 86400000).toISOString() : "";

  for (let page = 0; ; page++) {
    if (page >= MAX_PAGES) {
      truncated = true;
      console.warn(
        `[n8n-datatable] table ${dataTableId} has more than ${MAX_PAGES * MAX_PAGE_LIMIT} rows; ` +
          `result truncated. Check that 24_Monthly_Data_Archive is running.`,
      );
      break;
    }
    const params = new URLSearchParams({ limit: String(MAX_PAGE_LIMIT) });
    if (cursor) params.set("cursor", cursor);
    // HOTFIX (Nov 10): the server-side filter is NOT sent any more (filtered requests to the conversations
    // table never finished). Rows are read as before and filtered locally below (same result).
    if (SERVER_FILTER_ENABLED && sinceIso && !noServerFilter.has(dataTableId))
      params.set(
        "filter",
        JSON.stringify({
          type: "and",
          filters: [{ columnName: column, condition: "gte", value: sinceIso }],
        }),
      );

    const res = await fetchPage(
      `${N8N_BASE}/api/v1/data-tables/${dataTableId}/rows?${params.toString()}`,
      apiKey,
    );
    if (!res.ok && sinceIso && !noServerFilter.has(dataTableId) && res.status === 400) {
      // The API did not accept the filter: read everything and filter here (same result, slower).
      noServerFilter.add(dataTableId);
      return loadTable<T>(dataTableId, q);
    }
    if (!res.ok) {
      const body = await res.text().catch(() => "");
      throw new Error(
        `n8n Data Table API returned ${res.status} for ${dataTableId}: ${body.slice(0, 300)}`,
      );
    }
    const json = (await res.json()) as { data: T[]; nextCursor: string | null };
    rows.push(...(json.data || []));
    if (!json.nextCursor) break;
    // Safety net: stop if the API repeats the same cursor or returns an empty page (no endless paging).
    if (json.nextCursor === cursor || !(json.data || []).length) break;
    cursor = json.nextCursor;
  }

  if (sinceIso) {
    const since = new Date(sinceIso).getTime();
    const kept = rows.filter(
      (r) =>
        (new Date(
          String(
            (r as Record<string, unknown>)[column] ??
              (r as Record<string, unknown>)["createdAt"] ??
              "",
          ),
        ).getTime() || 0) >= since,
    );
    rows.length = 0;
    rows.push(...kept);
  }
  return { rows, truncated };
}

/** The 'recent rows' query used by the dashboard (last 60 days by timestamp). */
export const RECENT_60_DAYS: TableQuery = { sinceDays: 60, dateColumn: "timestamp" };

/** Clients: built from Zoho by the backend when the Zoho wave is on `core` (plus n8n's own fields); n8n's table
 * otherwise, or whenever the backend cannot answer. */
async function loadClients<T>(dataTableId: string, q: TableQuery): Promise<DataTableResult<T>> {
  if ((await switchMode("wave2.zoho_sync")) === "core") {
    try {
      const res = await coreFetch("/v1/clients/rows", {
        method: "GET",
        actor: "dashboard",
        timeoutMs: 60_000,
      });
      if (res.ok) {
        const zoho = ((await res.json()) as { rows?: Record<string, unknown>[] }).rows ?? [];
        const n8n = await loadTable<Record<string, unknown>>(dataTableId, q).catch(() => null);
        return { rows: mergeClientRows(zoho, n8n?.rows ?? []) as T[], truncated: false };
      }
      console.warn("[n8n-datatable] backend clients answered", res.status, ": using n8n");
    } catch (err) {
      console.warn(
        "[n8n-datatable] backend clients unreachable: using n8n:",
        String(err).slice(0, 120),
      );
    }
  }
  return loadTable<T>(dataTableId, q);
}

/** Approvals: the backend's own records (they carry Accounting's choice per invoice) joined with n8n's table, the
 * newest approval of each company winning, once the approvals wave is on `core`. n8n's table otherwise. */
async function loadApprovals<T>(dataTableId: string, q: TableQuery): Promise<DataTableResult<T>> {
  const fromN8n = await loadTable<Record<string, unknown>>(dataTableId, q);
  if ((await switchMode("wave1.approvals")) !== "core") return fromN8n as DataTableResult<T>;
  try {
    const res = await coreFetch("/v1/approvals", {
      method: "GET",
      actor: "dashboard",
      timeoutMs: 30_000,
    });
    if (!res.ok) throw new Error(`status ${res.status}`);
    const mine = ((await res.json()) as { approvals?: Record<string, unknown>[] }).approvals ?? [];
    return { rows: mergeApprovalRows(mine, fromN8n.rows) as T[], truncated: fromN8n.truncated };
  } catch (err) {
    console.warn(
      "[n8n-datatable] backend approvals unavailable: using n8n:",
      String(err).slice(0, 120),
    );
    return fromN8n as DataTableResult<T>;
  }
}

// The Messages page tables: read from the backend once `wave3.messages` is on `core`; n8n otherwise (and whenever
// the backend cannot answer). message_logs follows the reminder wave (see REMINDER_TABLES).
const MESSAGE_TABLES: Record<string, string> = {
  "2WtfkEaHiBSzgItW": "conversations",
  ANfkZZDIrDuC4RjK: "escalations",
  JyGFOqTqI3QXHJbb: "promise_history",
};

async function loadMessageTable<T>(
  dataTableId: string,
  q: TableQuery,
): Promise<DataTableResult<T>> {
  if ((await switchMode("wave3.messages")) === "core") {
    try {
      const res = await coreFetch(`/v1/compat/tables/${MESSAGE_TABLES[dataTableId]}`, {
        method: "GET",
        actor: "dashboard",
        timeoutMs: 60_000,
      });
      if (res.ok) {
        let rows = ((await res.json()) as { rows?: Record<string, unknown>[] }).rows ?? [];
        if (q.sinceDays) {
          const since = Date.now() - q.sinceDays * 86400000;
          const col = q.dateColumn ?? "timestamp";
          rows = rows.filter((r) => (new Date(String(r[col] ?? "")).getTime() || 0) >= since);
        }
        return { rows: rows as T[], truncated: false };
      }
      console.warn("[n8n-datatable] backend messages answered", res.status, ": using n8n");
    } catch (err) {
      console.warn(
        "[n8n-datatable] backend messages unreachable: using n8n:",
        String(err).slice(0, 120),
      );
    }
  }
  return loadTable<T>(dataTableId, q);
}

// The reminder engine's own logs: the message log (every send and call), the daily run summary and the call reports.
// Read from the backend once `wave4.reminders` is on `core`. n8n's older rows are kept alongside while the n8n key
// still works (history), and dropped silently once n8n is retired. The backend's row wins for a run day both have.
const REMINDER_TABLES: Record<string, string> = {
  a32Z5oGcNi0xzefb: "message_logs",
  BVGj7FvvvVsg1QxY: "daily_run_logs",
  bqDZYdPyb3JaFAsM: "call_reports",
};

// Approval batches and the weekly AR remarks: kept by the backend once approvals run on it (n8n's older batches and
// remarks are imported there). n8n is only the fallback when the backend cannot answer.
const APPROVAL_TABLES: Record<string, string> = {
  "5N8DS9rNc7blMkfd": "approval_batches",
  "6YWtxR7cYbBfgkYS": "weekly_remarks",
};

async function loadApprovalTable<T>(
  dataTableId: string,
  q: TableQuery,
): Promise<DataTableResult<T>> {
  if ((await switchMode("wave1.approvals")) === "core") {
    try {
      const res = await coreFetch(`/v1/compat/tables/${APPROVAL_TABLES[dataTableId]}`, {
        method: "GET",
        actor: "dashboard",
        timeoutMs: 60_000,
      });
      if (res.ok)
        return {
          rows: (((await res.json()) as { rows?: unknown[] }).rows ?? []) as T[],
          truncated: false,
        };
      console.warn("[n8n-datatable] backend approval tables answered", res.status, ": using n8n");
    } catch (err) {
      console.warn(
        "[n8n-datatable] backend approval tables unreachable: using n8n:",
        String(err).slice(0, 120),
      );
    }
  }
  return loadTable<T>(dataTableId, q);
}

// The Reminder Queue: the backend's queue of this week once the reminder engine runs on it (n8n's table is no longer
// written). The Queue page reads it through /api/reminder-queue-list; this route is for every other reader (the AI
// assistant). n8n only when the backend cannot answer.
const QUEUE_TABLE_ID = "LixqhIFzsJKk3dll";

async function loadQueueTable<T>(dataTableId: string, q: TableQuery): Promise<DataTableResult<T>> {
  if ((await switchMode("wave4.reminders")) === "core") {
    try {
      const res = await coreFetch("/v1/compat/queue", {
        method: "GET",
        actor: "dashboard",
        timeoutMs: 30_000,
      });
      if (res.ok)
        return {
          rows: (((await res.json()) as { queue?: unknown[] }).queue ?? []) as T[],
          truncated: false,
        };
      console.warn("[n8n-datatable] backend queue answered", res.status, ": using n8n");
    } catch (err) {
      console.warn(
        "[n8n-datatable] backend queue unreachable: using n8n:",
        String(err).slice(0, 120),
      );
    }
  }
  return loadTable<T>(dataTableId, q);
}

// Workflow health: n8n's health checks watched n8n's workflows. On the reminder engine the engine's own alerts (same
// field names: severity, title, detail, affected, suggested_fix, first_seen, last_seen, occurrences) take their place.
const HEALTH_TABLE_ID = "vu4Ar3YK7tj0VaKy";

async function loadHealthTable<T>(dataTableId: string, q: TableQuery): Promise<DataTableResult<T>> {
  if ((await switchMode("wave4.reminders")) === "core") {
    try {
      const read = async (status: "open" | "resolved") => {
        const res = await coreFetch(`/v1/engine/alerts?status=${status}`, {
          method: "GET",
          actor: "dashboard",
          timeoutMs: 30_000,
        });
        if (!res.ok) throw new Error(`status ${res.status}`);
        const items = ((await res.json()) as { items?: Record<string, unknown>[] }).items ?? [];
        return items.map((a) => ({ ...a, status }));
      };
      const [open, resolved] = await Promise.all([read("open"), read("resolved")]);
      return { rows: [...open, ...resolved] as T[], truncated: false };
    } catch (err) {
      console.warn(
        "[n8n-datatable] engine alerts unavailable: using n8n:",
        String(err).slice(0, 120),
      );
    }
  }
  return loadTable<T>(dataTableId, q);
}

async function loadReminderTable<T>(
  dataTableId: string,
  q: TableQuery,
): Promise<DataTableResult<T>> {
  if ((await switchMode("wave4.reminders")) === "core") {
    try {
      const res = await coreFetch(`/v1/compat/tables/${REMINDER_TABLES[dataTableId]}`, {
        method: "GET",
        actor: "dashboard",
        timeoutMs: 60_000,
      });
      if (res.ok) {
        // The backend already serves n8n's imported history beside its own rows: nothing is merged here.
        let mine = ((await res.json()) as { rows?: Record<string, unknown>[] }).rows ?? [];
        if (q.sinceDays) {
          const since = Date.now() - q.sinceDays * 86400000;
          const col = q.dateColumn ?? "timestamp";
          mine = mine.filter((r) => (new Date(String(r[col] ?? "")).getTime() || 0) >= since);
        }
        return { rows: mine as T[], truncated: false };
      }
      console.warn("[n8n-datatable] backend reminder logs answered", res.status, ": using n8n");
    } catch (err) {
      console.warn(
        "[n8n-datatable] backend reminder logs unreachable: using n8n:",
        String(err).slice(0, 120),
      );
    }
  }
  return loadTable<T>(dataTableId, q);
}

function startLoad<T>(dataTableId: string, q: TableQuery): Promise<DataTableResult<T>> {
  const key = keyOf(dataTableId, q);
  const p = (
    dataTableId === CLIENTS_TABLE_ID
      ? loadClients<T>(dataTableId, q)
      : dataTableId === APPROVALS_TABLE_ID
        ? loadApprovals<T>(dataTableId, q)
        : dataTableId in MESSAGE_TABLES
          ? loadMessageTable<T>(dataTableId, q)
          : dataTableId in REMINDER_TABLES
            ? loadReminderTable<T>(dataTableId, q)
            : dataTableId in APPROVAL_TABLES
              ? loadApprovalTable<T>(dataTableId, q)
              : dataTableId === QUEUE_TABLE_ID
                ? loadQueueTable<T>(dataTableId, q)
                : dataTableId === HEALTH_TABLE_ID
                  ? loadHealthTable<T>(dataTableId, q)
                  : loadTable<T>(dataTableId, q)
  )
    .then(async (value) => {
      const entry = { at: Date.now(), value };
      cache.set(key, entry);
      return value;
    })
    .finally(() => inFlight.delete(key));
  inFlight.set(key, p as Promise<DataTableResult<unknown>>);
  return p;
}

/**
 * Rows plus a `truncated` flag. Order: this server's memory -> n8n. Fresh for CACHE_TTL_MS;
 * up to STALE_MAX_MS old the cached copy is returned at once and refreshed in the background.
 * Pass fresh=true to bypass all caches.
 */
export async function fetchDataTable<T = Record<string, unknown>>(
  dataTableId: string,
  opts: { fresh?: boolean } & TableQuery = {},
): Promise<DataTableResult<T>> {
  const result = await fetchDataTableRaw<T>(dataTableId, opts);
  return dataTableId === CLIENTS_TABLE_ID ? clientsAsOfToday(result) : result;
}

// Clients: invoice statuses and overdue/current totals as of TODAY (lib/live-status.ts), for every page.
// Worked out once per cached result and day.
const APPROVALS_TABLE_ID = "3IvKKI4AwrBlDeOo";
const CLIENTS_TABLE_ID = "rJpqXxmxhqJnlLrJ";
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

async function fetchDataTableRaw<T = Record<string, unknown>>(
  dataTableId: string,
  opts: { fresh?: boolean } & TableQuery = {},
): Promise<DataTableResult<T>> {
  const q: TableQuery = { sinceDays: opts.sinceDays, dateColumn: opts.dateColumn };
  const key = keyOf(dataTableId, q);
  const now = Date.now();
  const pending = inFlight.get(key) as Promise<DataTableResult<T>> | undefined;
  if (!opts.fresh) {
    const hit = cache.get(key);
    if (hit && Date.now() - hit.at < CACHE_TTL_MS) return hit.value as DataTableResult<T>;
    if (hit && Date.now() - hit.at < STALE_MAX_MS) {
      if (!inFlight.get(key))
        void startLoad<T>(dataTableId, q).catch((err) =>
          console.error(`[n8n-datatable] background refresh of ${key} failed:`, err),
        );
      return hit.value as DataTableResult<T>;
    }
  }
  if (pending) return pending;
  return startLoad<T>(dataTableId, q);
}

/** Backwards-compatible helper used by the existing routes: rows only. */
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

/**
 * Update rows matching `filters` (all must match) in an n8n data table, then clear the read
 * cache for that table. n8n has used both PATCH /rows/update and PATCH /rows for this, so the
 * first is tried and the second used if the first is not found.
 */
export async function updateDataTableRows(
  dataTableId: string,
  filters: { columnName: string; value: string | number | boolean }[],
  data: Record<string, unknown>,
): Promise<void> {
  const apiKey = await getEnv("N8N_API_KEY");
  if (!apiKey) throw new Error("N8N_API_KEY is not configured");
  const body = JSON.stringify({
    filter: {
      type: "and",
      filters: filters.map((f) => ({ columnName: f.columnName, condition: "eq", value: f.value })),
    },
    data,
  });
  const headers = { "X-N8N-API-KEY": apiKey, "Content-Type": "application/json" };
  let res = await fetch(`${N8N_BASE}/api/v1/data-tables/${dataTableId}/rows/update`, {
    method: "PATCH",
    headers,
    body,
  });
  if (res.status === 404 || res.status === 405) {
    res = await fetch(`${N8N_BASE}/api/v1/data-tables/${dataTableId}/rows`, {
      method: "PATCH",
      headers,
      body,
    });
  }
  if (!res.ok) {
    const text = await res.text().catch(() => "");
    throw new Error(`n8n data table update failed (${res.status}): ${text.slice(0, 300)}`);
  }
  for (const key of [...cache.keys()]) if (key.includes(dataTableId)) cache.delete(key);
}

/** Forget the cached rows of one table, so the next read shows a change made elsewhere. */
export function clearDataTableCache(dataTableId: string): void {
  for (const key of [...cache.keys()]) if (key.includes(dataTableId)) cache.delete(key);
}

/** Insert rows into an n8n data table (used by the assistant's audit log). */
export async function insertDataTableRows(
  dataTableId: string,
  rows: Record<string, unknown>[],
): Promise<void> {
  if (!rows.length) return;
  const apiKey = await getEnv("N8N_API_KEY");
  if (!apiKey) throw new Error("N8N_API_KEY is not configured");
  const res = await fetch(`${N8N_BASE}/api/v1/data-tables/${dataTableId}/rows`, {
    method: "POST",
    headers: { "X-N8N-API-KEY": apiKey, "Content-Type": "application/json" },
    body: JSON.stringify({ data: rows, returnType: "count" }),
  });
  if (!res.ok) {
    const text = await res.text().catch(() => "");
    throw new Error(`n8n data table insert failed (${res.status}): ${text.slice(0, 300)}`);
  }
  for (const key of [...cache.keys()]) if (key.includes(dataTableId)) cache.delete(key);
}
