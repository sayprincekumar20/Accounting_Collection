import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

// /api/escalations must pass the status on: the Email and Calls pages hide resolved cases with it (Prince, 16 Dec).
const CORE = "https://core.test";
beforeEach(() => {
  process.env["CORE_URL"] = CORE;
  process.env["CORE_API_KEY"] = "core-key";
});
afterEach(() => {
  vi.unstubAllGlobals();
  vi.resetModules();
  delete process.env["CORE_URL"];
  delete process.env["CORE_API_KEY"];
});

describe("GET /api/escalations", () => {
  it("returns each case's status and who handled it", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(async () =>
        Response.json({
          rows: [
            { entry_id: "E-1", ref: "E-1", client_id: "Z___z@x.com", client_name: "Z", channel: "EMAIL",
              reason: "Claims paid", status: "DONE", resolved_by: "Ana", handled_at: "2026-12-15T01:00:00Z",
              timestamp: "2026-12-10T04:04:00Z" },
          ],
          next_cursor: null,
        }),
      ),
    ); // prettier-ignore
    const { Route } = await import("../src/routes/api/escalations");
    const h = (
      Route as unknown as { options: { server: { handlers: { GET: () => Promise<Response> } } } }
    ).options.server.handlers;
    const out = (await (await h.GET()).json()) as { escalations: Record<string, unknown>[] };
    expect(out.escalations[0]).toMatchObject({
      entry_id: "E-1",
      status: "DONE",
      resolved_by: "Ana",
    });
  });
});
