import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { clearSwitchCache } from "../src/lib/core-client";

// No real data, no network: a stand-in backend. Nothing here can message or call anyone.
const CORE = "https://core.example";
let mode = "n8n";
let backend: (url: string) => Response | Promise<Response>;
let urls: string[] = [];

beforeEach(() => {
  mode = "n8n";
  urls = [];
  backend = () => Response.json({}, { status: 404 });
  clearSwitchCache();
  process.env["CORE_URL"] = CORE;
  process.env["CORE_API_KEY"] = "core-key";
  vi.stubGlobal(
    "fetch",
    vi.fn(async (url: string) => {
      const u = String(url);
      urls.push(u);
      if (u === `${CORE}/v1/switches`)
        return Response.json({ items: [{ key: "wave4.reminders", mode }] });
      return backend(u);
    }),
  );
});
afterEach(() => {
  vi.unstubAllGlobals();
  delete process.env["CORE_URL"];
  delete process.env["CORE_API_KEY"];
});

type Handlers = Record<string, (c: { request: Request }) => Promise<Response>>;
const get = async (file: string) => {
  const mod = (await import(file)) as {
    Route: { options: { server: { handlers: Handlers } } };
  };
  return mod.Route.options.server.handlers["GET"]!({
    request: new Request("https://dash.example/"),
  });
};

describe("Queue and counters follow the reminder switch", () => {
  it("the Queue is the backend's own once wave4.reminders is core", async () => {
    mode = "core";
    backend = () => Response.json({ queue: [{ queue_id: "7", queue_status: "PENDING" }] });
    const out = await (await get("../src/routes/api/reminder-queue-list.ts")).json();
    expect(out.queue).toEqual([{ queue_id: "7", queue_status: "PENDING" }]);
    expect(urls).toContain(`${CORE}/v1/compat/queue`);
  });

  it("the counters are the backend's own once wave4.reminders is core", async () => {
    mode = "core";
    backend = () =>
      Response.json({ counters: [{ channel: "sms", sent_count: 12, daily_limit: 100 }] });
    const out = await (await get("../src/routes/api/channel-counters.ts")).json();
    expect(out.counters[0]).toMatchObject({ channel: "sms", sent_count: 12 });
    expect(urls).toContain(`${CORE}/v1/compat/counters`);
  });

  it("on n8n the backend is not asked for the queue or the counters", async () => {
    await get("../src/routes/api/reminder-queue-list.ts").catch(() => null);
    await get("../src/routes/api/channel-counters.ts").catch(() => null);
    expect(
      urls.some((u) => u.includes("/v1/compat/queue") || u.includes("/v1/compat/counters")),
    ).toBe(false);
  });
});
