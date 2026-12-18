// @vitest-environment jsdom
import { afterEach, describe, expect, it, vi } from "vitest";
import { installFreshFetch, markRefresh } from "../src/lib/fresh-fetch";
import { FRESH_HEADER } from "../src/lib/response-cache";

afterEach(() => {
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

describe("Refresh asks the server for new data", () => {
  it("for 5 seconds after Refresh, the page's /api reads carry the fresh header; other requests do not", async () => {
    vi.useFakeTimers();
    const seen: { url: string; fresh: string | null }[] = [];
    const base = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      seen.push({ url: String(input), fresh: new Headers(init?.headers).get(FRESH_HEADER) });
      return new Response("{}");
    });
    vi.stubGlobal("fetch", base);
    installFreshFetch();
    installFreshFetch(); // installing twice wraps once
    await fetch("/api/clients-list");
    markRefresh();
    await fetch("/api/clients-list", { headers: { Accept: "application/json" } });
    await fetch("https://elsewhere.example/x");
    await fetch("/api/contact-approvals", { method: "POST" });
    vi.advanceTimersByTime(5_100);
    await fetch("/api/clients-list");
    expect(seen.map((s) => s.fresh)).toEqual([null, "1", null, null, null]);
    expect(base).toHaveBeenCalledTimes(5);
  });
});
