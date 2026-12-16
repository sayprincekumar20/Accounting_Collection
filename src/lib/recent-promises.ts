// Recent payment promises on the Overview: each client's newest promise only, newest first, with its state.
// Pure: tested in tests/recent-promises.test.ts.

export interface PromiseRow {
  client_name: string;
  client_id?: string;
  channel: string;
  reason: string;
  promise_date: string;
  recorded_at?: string;
  status?: string;
}

export type PromiseState = "Open" | "Past due" | "Kept" | "Broken";

/** `today` is the Manila date (YYYY-MM-DD). Cancelled promises are expected to be removed before. */
export function recentPromises(
  rows: PromiseRow[],
  today: string,
): (PromiseRow & { state: PromiseState })[] {
  const ms = (v: string | undefined) => new Date(v ?? "").getTime() || 0;
  const newest = new Map<string, PromiseRow>();
  for (const r of rows) {
    const key = (r.client_id || r.client_name).trim().toLowerCase();
    const seen = newest.get(key);
    if (!seen || ms(r.recorded_at) > ms(seen.recorded_at)) newest.set(key, r);
  }
  return [...newest.values()]
    .sort((a, b) => ms(b.recorded_at) - ms(a.recorded_at))
    .map((r) => {
      const status = (r.status ?? "").toLowerCase();
      const state: PromiseState =
        status === "kept"
          ? "Kept"
          : status === "broken"
            ? "Broken"
            : r.promise_date.slice(0, 10) < today
              ? "Past due"
              : "Open";
      return { ...r, state };
    });
}
