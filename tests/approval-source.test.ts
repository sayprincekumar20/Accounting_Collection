// Each approval batch says where it came from: the Collection Approvals page, the AI assistant chat, or a list
// uploaded to the AI assistant (with the file name), so the batch report can show it.
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

const CORE = "https://core.example";
let posted: Record<string, unknown>[] = [];
beforeEach(() => {
  posted = [];
  process.env["CORE_URL"] = CORE;
  process.env["CORE_API_KEY"] = "k";
  vi.resetModules();
  vi.stubGlobal(
    "fetch",
    vi.fn(async (url: string, init?: RequestInit) => {
      if (String(url) === `${CORE}/v1/switches`)
        return Response.json({ items: [{ key: "wave1.approvals", mode: "core" }] });
      if (String(url) === `${CORE}/v1/approvals`) {
        posted.push(JSON.parse(String(init?.body)));
        return Response.json({ ok: true, saved: 1, warnings: [] });
      }
      return Response.json({});
    }),
  );
});
afterEach(() => {
  vi.unstubAllGlobals();
  delete process.env["CORE_URL"];
  delete process.env["CORE_API_KEY"];
});
const item = { client_id: "A___a@x.co", client_name: "A", approved: true };

describe("approval source", () => {
  it("the Collection Approvals page is 'dashboard'", async () => {
    const { saveApprovals } = await import("../src/lib/approvals-engine");
    await saveApprovals([item] as never, "Prince");
    expect(posted[0]).toMatchObject({ source: "dashboard" });
  });
  it("the AI assistant chat and an uploaded list say so, the list with its file name", async () => {
    const { approveClients } = await import("../src/lib/n8n-actions");
    await approveClients("Prince", [item], { source: "assistant" });
    await approveClients("Prince", [item], { source: "assistant_list", note: "List: Dec.xlsx" });
    expect(posted[0]).toMatchObject({ source: "assistant" });
    expect(posted[1]).toMatchObject({ source: "assistant_list", note: "List: Dec.xlsx" });
  });
});
