import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

vi.mock("../src/lib/env", () => ({
  getEnv: async (k: string) => (k === "N8N_API_KEY" ? "test-key" : process.env[k]),
}));

const CORE = "https://core.example";
const BATCHES = "5N8DS9rNc7blMkfd";
const REMARKS = "6YWtxR7cYbBfgkYS";
let urls: string[] = [];
let mode: "n8n" | "core" = "core";
let coreDown = false;

beforeEach(() => {
  urls = [];
  mode = "core";
  coreDown = false;
  process.env["CORE_URL"] = CORE;
  process.env["CORE_API_KEY"] = "k";
  vi.resetModules();
  vi.stubGlobal(
    "fetch",
    vi.fn(async (url: string) => {
      urls.push(String(url));
      if (String(url) === `${CORE}/v1/switches`)
        return Response.json({ items: [{ key: "wave1.approvals", mode }] });
      if (String(url).startsWith(`${CORE}/v1/compat/tables/`)) {
        if (coreDown) throw new Error("down");
        return Response.json({ rows: [{ source: "core" }] });
      }
      return Response.json({ data: [{ source: "n8n" }], nextCursor: null });
    }),
  );
});
afterEach(() => vi.unstubAllGlobals());

const sources = async (id: string) => {
  const mod = await import("../src/lib/n8n-datatable");
  return (await mod.fetchDataTable<{ source: string }>(id, { fresh: true })).rows.map(
    (r) => r.source,
  );
};

describe("approval batches and weekly remarks", () => {
  it("come from the backend when approvals run on it", async () => {
    expect(await sources(BATCHES)).toEqual(["core"]);
    expect(await sources(REMARKS)).toEqual(["core"]);
    expect(urls.some((u) => u.includes("/v1/compat/tables/approval_batches"))).toBe(true);
    expect(urls.some((u) => u.includes("n8n.cloud"))).toBe(false);
  });
  it("stay on n8n when approvals are on n8n, and fall back to n8n if the backend is down", async () => {
    mode = "n8n";
    expect(await sources(BATCHES)).toEqual(["n8n"]);
    mode = "core";
    coreDown = true;
    expect(await sources(REMARKS)).toEqual(["n8n"]);
  });
});
