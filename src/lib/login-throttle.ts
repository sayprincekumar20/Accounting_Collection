// Brute-force protection for the dashboard login: after MAX_FAILURES wrong passwords from one
// address within WINDOW_MS, further attempts are refused until the window passes. In memory (one
// dashboard container); a restart clears it, which is acceptable for this purpose.
export const WINDOW_MS = 10 * 60 * 1000;
export const MAX_FAILURES = 8;

const failures = new Map<string, number[]>();

/** The caller's address: the first X-Forwarded-For entry (Traefik sets it), else "unknown". */
export function clientKey(request: Request): string {
  const forwarded = request.headers.get("x-forwarded-for") || "";
  return forwarded.split(",")[0]?.trim() || request.headers.get("x-real-ip") || "unknown";
}

function recent(key: string, now: number): number[] {
  const list = (failures.get(key) ?? []).filter((t) => now - t < WINDOW_MS);
  if (list.length) failures.set(key, list);
  else failures.delete(key);
  return list;
}

export function isBlocked(key: string, now = Date.now()): boolean {
  return recent(key, now).length >= MAX_FAILURES;
}

export function recordFailure(key: string, now = Date.now()): void {
  const list = recent(key, now);
  list.push(now);
  failures.set(key, list);
  if (failures.size > 5000) {
    for (const k of failures.keys()) recent(k, now); // drop expired entries
  }
}

export function clearFailures(key: string): void {
  failures.delete(key);
}
