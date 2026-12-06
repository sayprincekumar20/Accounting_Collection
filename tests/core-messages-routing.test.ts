import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

vi.mock("../src/lib/env", () => ({
  getEnv: async (k: string) => (k === "N8N_API_KEY" ? "test-key" : process.env[k]),
}));

const CORE = "https://core.example";
const CONVERSATIONS = "2WtfkEaHiBSzgItW";
const ESCALATIONS = "ANfkZZDIrDuC4RjK";
const PROMISES = "JyGFOqTqI3QXHJbb";

let urls: string[] = [];
let mode: "n8n" | "shadow" | "core" = "n8n";
let coreDown = false;

beforeEach(async () => {
  urls = [];
  mode = "n8n";
  coreDown = false;
  process.env["CORE_URL"] = CORE + "/";
  process.env["CORE_API_KEY"] = "core-key";
  vi.resetModules();
  vi.stubGlobal(
    "fetch",
    vi.fn(async (url: string) => {
      urls.push(String(url));
      if (String(url) === `${CORE}/v1/switches`)
        return Response.json({ items: [{ key: "wave3.messages", mode }] });
      if (String(url).startsWith(`${CORE}/v1/compat/tables/`)) {
        if (coreDown) throw new Error("connect ECONNREFUSED");
        return Response.json({ rows: [{ source: "core", timestamp: new Date().toISOString() }] });
      }
      return Response.json({
        data: [{ source: "n8n", timestamp: new Date().toISOString() }],
        nextCursor: null,
      });
    }),
  );
});
afterEach(() => {
  vi.unstubAllGlobals();
  delete process.env["CORE_URL"];
  delete process.env["CORE_API_KEY"];
});

const read = async (id: string) => {
  const mod = await import("../src/lib/n8n-datatable");
  const r = await mod.fetchDataTable<{ source: string }>(id, { fresh: true });
  return r.rows.map((x) => x.source);
};
const coreCalls = () => urls.filter((u) => u.startsWith(`${CORE}/v1/compat/`));
const n8nCalls = () => urls.filter((u) => u.includes("/api/v1/data-tables/"));

describe("Messages: which engine the conversation tables come from", () => {
  it("on n8n it reads n8n only and never asks the backend for rows", async () => {
    expect(await read(CONVERSATIONS)).toEqual(["n8n"]);
    expect(coreCalls()).toHaveLength(0);
  });

  it("on core the three message tables come from the backend and n8n is not read", async () => {
    mode = "core";
    for (const id of [CONVERSATIONS, ESCALATIONS, PROMISES])
      expect(await read(id)).toEqual(["core"]);
    expect(coreCalls().map((u) => u.split("/").pop())).toEqual([
      "conversations",
      "escalations",
      "promise_history",
    ]);
    expect(n8nCalls()).toHaveLength(0);
  });

  it("if the backend cannot answer, it falls back to n8n (the rollback path)", async () => {
    mode = "core";
    coreDown = true;
    expect(await read(CONVERSATIONS)).toEqual(["n8n"]);
  });

  it("shadow still reads n8n, and message_logs always stays on n8n", async () => {
    mode = "shadow";
    expect(await read(CONVERSATIONS)).toEqual(["n8n"]);
    mode = "core";
    expect(await read("a32Z5oGcNi0xzefb")).toEqual(["n8n"]);
  });
});
