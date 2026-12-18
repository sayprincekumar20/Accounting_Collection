// SERVER-ONLY. A short shared memory for the dashboard's slowest lists (clients, queue, approvals, and the lists read
// straight from Gmail, Vapi and Telerivet). Several pages and windows ask for the same list; without this each one
// waited 1-3 s for its own copy (Prince's browser timings, 18 Dec 2026).
//  - Up to 30 s old: the saved copy is returned at once.
//  - 30 s to 2 min old: the saved copy is returned at once and a new one loads in the background.
//  - Older, or the Refresh button (FRESH_HEADER): load anew and save it.
//  - Any change made from the dashboard (a non-GET /api request, see auth-gate) forgets everything.
//  - Only 200 answers are kept. Requests that arrive together share one load.

export const FRESH_HEADER = "x-rgf-fresh";
const FRESH_MS = 30_000;
const STALE_MS = 120_000;

interface Saved {
  at: number;
  status: number;
  type: string;
  body: string;
}
const saved = new Map<string, Saved>();
const loading = new Map<string, Promise<Saved>>();
let generation = 0;

export function clearResponseCache(): void {
  saved.clear();
  loading.clear();
  generation += 1;
}

function load(key: string, produce: () => Promise<Response>): Promise<Saved> {
  const running = loading.get(key);
  if (running) return running;
  const gen = generation;
  const job: { p?: Promise<Saved> } = {};
  job.p = (async () => {
    try {
      const res = await produce();
      const entry: Saved = {
        at: Date.now(),
        status: res.status,
        type: res.headers.get("content-type") ?? "application/json",
        body: await res.text(),
      };
      // A change made while this was loading may not be in it: keep it only if nothing was cleared meanwhile.
      if (res.status === 200 && gen === generation) saved.set(key, entry);
      return entry;
    } finally {
      if (loading.get(key) === job.p) loading.delete(key);
    }
  })();
  loading.set(key, job.p);
  return job.p;
}

const answer = (e: Saved) =>
  new Response(e.body, {
    status: e.status,
    headers: { "Content-Type": e.type, "Cache-Control": "no-store" },
  });

/** Refresh asked for: the FRESH_HEADER the Refresh button adds, or ?fresh=1. */
export const wantsFresh = (request: Request) =>
  !!request.headers.get(FRESH_HEADER) || new URL(request.url).searchParams.get("fresh") === "1";

/** The saved copy's name: the path and query, without ?fresh. */
export function cacheKey(request: Request): string {
  const u = new URL(request.url);
  u.searchParams.delete("fresh");
  return u.pathname + u.search;
}

export async function cachedResponse(
  key: string,
  request: Request,
  produce: () => Promise<Response>,
): Promise<Response> {
  const hit = saved.get(key);
  const age = hit ? Date.now() - hit.at : Infinity;
  if (hit && !wantsFresh(request)) {
    if (age <= FRESH_MS) return answer(hit);
    if (age <= STALE_MS) {
      void load(key, produce).catch(() => undefined);
      return answer(hit);
    }
  }
  return answer(await load(key, produce));
}

/** Wrap a GET handler: `GET: withResponseCache(async ({ request }) => ...)`. */
export function withResponseCache<C extends { request: Request }>(
  handler: (ctx: C) => Promise<Response>,
): (ctx: C) => Promise<Response> {
  return (ctx) => cachedResponse(cacheKey(ctx.request), ctx.request, () => handler(ctx));
}
