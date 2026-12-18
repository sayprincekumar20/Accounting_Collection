// BROWSER. After a Refresh button is pressed, the page's /api reads for the next few seconds ask the server for new
// data (FRESH_HEADER), skipping its short shared memory (response-cache.ts). Everything else is left as it is.
import { FRESH_HEADER } from "./response-cache";

const WINDOW_MS = 5_000;
let refreshedAt = -Infinity;
let installed = false;

export function markRefresh(): void {
  refreshedAt = Date.now();
}

const isApiRead = (input: RequestInfo | URL, init?: RequestInit): boolean => {
  const method = (init?.method ?? (input instanceof Request ? input.method : "GET")).toUpperCase();
  if (method !== "GET") return false;
  const raw = input instanceof Request ? input.url : String(input);
  try {
    const u = new URL(raw, window.location.origin);
    return u.origin === window.location.origin && u.pathname.startsWith("/api/");
  } catch {
    return false;
  }
};

export function installFreshFetch(): void {
  if (installed || typeof window === "undefined") return;
  installed = true;
  const original = window.fetch.bind(window);
  window.fetch = (input: RequestInfo | URL, init?: RequestInit) => {
    if (Date.now() - refreshedAt > WINDOW_MS || !isApiRead(input, init))
      return original(input, init);
    const headers = new Headers(
      init?.headers ?? (input instanceof Request ? input.headers : undefined),
    );
    headers.set(FRESH_HEADER, "1");
    return original(input, { ...init, headers });
  };
}
