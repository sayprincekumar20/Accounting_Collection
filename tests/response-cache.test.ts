import { afterEach, describe, expect, it, vi } from "vitest";
import { cachedResponse, clearResponseCache, FRESH_HEADER } from "../src/lib/response-cache";

afterEach(() => {
  clearResponseCache();
  vi.useRealTimers();
});
const get = (fresh = false) =>
  new Request("https://dash.example/api/clients-list", {
    headers: fresh ? { [FRESH_HEADER]: "1" } : {},
  });
const counter = () => {
  let n = 0;
  const produce = async () => {
    n += 1;
    return Response.json({ n });
  };
  return { produce, count: () => n };
};

describe("server response cache", () => {
  it("answers a second request within 30 seconds from the saved copy", async () => {
    const c = counter();
    expect(await (await cachedResponse("clients", get(), c.produce)).json()).toEqual({ n: 1 });
    expect(await (await cachedResponse("clients", get(), c.produce)).json()).toEqual({ n: 1 });
    expect(c.count()).toBe(1);
  });
  it("shares one load between requests that arrive together", async () => {
    const c = counter();
    const [a, b] = await Promise.all([
      cachedResponse("clients", get(), c.produce),
      cachedResponse("clients", get(), c.produce),
    ]);
    expect([await a.json(), await b.json()]).toEqual([{ n: 1 }, { n: 1 }]);
    expect(c.count()).toBe(1);
  });
  it("after 30 seconds serves the saved copy at once and reloads in the background; after 2 minutes waits", async () => {
    vi.useFakeTimers();
    const c = counter();
    await cachedResponse("clients", get(), c.produce);
    vi.advanceTimersByTime(31_000);
    expect(await (await cachedResponse("clients", get(), c.produce)).json()).toEqual({ n: 1 });
    await vi.runAllTimersAsync();
    expect(c.count()).toBe(2);
    expect(await (await cachedResponse("clients", get(), c.produce)).json()).toEqual({ n: 2 });
    vi.advanceTimersByTime(121_000);
    expect(await (await cachedResponse("clients", get(), c.produce)).json()).toEqual({ n: 3 });
  });
  it("Refresh (the fresh header) always loads anew and saves the new copy", async () => {
    const c = counter();
    await cachedResponse("clients", get(), c.produce);
    expect(await (await cachedResponse("clients", get(true), c.produce)).json()).toEqual({ n: 2 });
    expect(await (await cachedResponse("clients", get(), c.produce)).json()).toEqual({ n: 2 });
  });
  it("never saves an error answer", async () => {
    let n = 0;
    const failing = async () => {
      n += 1;
      return Response.json({ error: "down" }, { status: 502 });
    };
    expect((await cachedResponse("clients", get(), failing)).status).toBe(502);
    await cachedResponse("clients", get(), failing);
    expect(n).toBe(2);
  });
  it("clearResponseCache forgets everything (any change made from the dashboard)", async () => {
    const c = counter();
    await cachedResponse("clients", get(), c.produce);
    clearResponseCache();
    await cachedResponse("clients", get(), c.produce);
    expect(c.count()).toBe(2);
  });
  it("keeps the content type and adds no-store so the browser itself does not cache", async () => {
    const c = counter();
    const r = await cachedResponse("clients", get(), c.produce);
    expect(r.headers.get("content-type")).toContain("application/json");
    expect(r.headers.get("cache-control")).toBe("no-store");
  });
});
