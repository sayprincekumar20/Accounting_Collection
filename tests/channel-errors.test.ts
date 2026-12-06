import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

vi.mock("../src/lib/env", () => ({ getEnv: async (k: string) => process.env[k] }));
vi.mock("../src/lib/n8n-datatable", () => ({
  RECENT_60_DAYS: { sinceDays: 60, dateColumn: "timestamp" },
  fetchAllDataTableRows: async () => [],
  fetchDataTable: async () => ({ rows: [], truncated: false }),
  truncationHeaders: () => ({}),
}));
import { readOrThrow } from "../src/lib/api-error";

type Handler = (ctx: { request: Request }) => Promise<Response>;
const get = async (mod: string) => {
  const route = (await import(mod)).Route as unknown as {
    options: { server: { handlers: Record<string, Handler> } };
  };
  return route.options.server.handlers["GET"]!({ request: new Request("https://dash.example/x") });
};

beforeEach(() => {
  delete process.env["VAPI_PRIVATE_KEY"];
  delete process.env["TELERIVET_API_KEY"];
  vi.stubGlobal(
    "fetch",
    vi.fn(async () => new Response("Invalid Key", { status: 401 })),
  );
});
afterEach(() => vi.unstubAllGlobals());

describe("a page shows why a channel could not load", () => {
  it("readOrThrow returns the data, or throws the server's own explanation", async () => {
    expect(await readOrThrow<{ a: number }>(Response.json({ a: 1 }), "x")).toEqual({ a: 1 });
    await expect(
      readOrThrow(Response.json({ error: "Failed", detail: "KEY missing" }, { status: 502 }), "x"),
    ).rejects.toThrow("KEY missing");
    await expect(
      readOrThrow(new Response("oops", { status: 500 }), "Could not load"),
    ).rejects.toThrow("Could not load");
  });

  it("Viber answers with the cause when the Telerivet key is missing", async () => {
    const res = await get("../src/routes/api/viber-conversations");
    const body = (await res.json()) as { error: string; detail?: string };
    expect(res.status).toBe(502);
    expect(body.detail).toContain("TELERIVET_API_KEY");
  });

  it("Voice answers with the cause when Vapi refuses the key", async () => {
    const res = await get("../src/routes/api/vapi-calls-list");
    const body = (await res.json()) as { error: string; detail?: string };
    expect(res.status).toBe(500);
    expect(body.detail).toContain("401");
  });
});
