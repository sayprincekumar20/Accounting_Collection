import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

vi.mock("../src/lib/env", () => ({
  getEnv: async (k: string) => process.env[k],
  requireSecret: async () => "secret",
}));

const CORE = "https://core.example";
let urls: { url: string; method: string }[] = [];
let mode: "n8n" | "shadow" | "core" = "core";
let rows: Record<string, unknown>[] = [];

beforeEach(() => {
  urls = [];
  mode = "core";
  rows = [];
  process.env["CORE_URL"] = CORE;
  process.env["CORE_API_KEY"] = "core-key";
  vi.resetModules();
  vi.stubGlobal(
    "fetch",
    vi.fn(async (url: string, init?: { method?: string }) => {
      urls.push({ url: String(url), method: init?.method ?? "GET" });
      if (String(url) === `${CORE}/v1/switches`)
        return Response.json({ items: [{ key: "wave4.reminders", mode }] });
      if (String(url).startsWith(`${CORE}/v1/engine/queue?`)) return Response.json({ rows });
      if (String(url).includes("/call-again")) return Response.json({ result: "STARTED" });
      return Response.json({ ok: true, reply: "from n8n" });
    }),
  );
});
afterEach(() => vi.unstubAllGlobals());

describe("dashboard contact buttons when the engine runs the reminders", () => {
  it("Call again goes to the engine's call-again for the unreached call row, never to n8n", async () => {
    rows = [
      { id: 7, kind: "CALL", status: "CALL_NOT_REACHED", group_key: "client-1" },
      { id: 8, kind: "CALL", status: "SENT", group_key: "client-2" },
    ];
    const { callNow } = await import("../src/lib/n8n-actions");
    const out = await callNow("Ana", "client-1");
    expect(out.ok).toBe(true);
    expect(
      urls.some((u) => u.url === `${CORE}/v1/engine/queue/7/call-again` && u.method === "POST"),
    ).toBe(true);
    expect(urls.some((u) => u.url.includes("n8n.cloud"))).toBe(false);
  });

  it("Call again says so plainly when the client has no unreached call, and calls nobody", async () => {
    rows = [{ id: 8, kind: "CALL", status: "SENT", group_key: "client-2" }];
    const { callNow } = await import("../src/lib/n8n-actions");
    const out = await callNow("Ana", "client-2");
    expect(out.ok).toBe(false);
    expect(out.reply).toMatch(/not reached/i);
    expect(urls.some((u) => u.url.includes("call-again"))).toBe(false);
  });

  it("Contact now does not start the paused n8n process; it explains the engine schedule", async () => {
    const { contactClients } = await import("../src/lib/n8n-actions");
    const out = await contactClients("Ana", ["ACME"]);
    expect(out.reply).toMatch(/engine/i);
    expect(urls.some((u) => u.url.includes("n8n.cloud"))).toBe(false);
  });

  it("the assistant's one-off reminder is not sent through paused n8n", async () => {
    const { sendReminderViaN8n } = await import("../src/lib/n8n-actions");
    const out = await sendReminderViaN8n({
      requestedBy: "Ana",
      clientId: "client-1",
      channel: "email",
      subject: "s",
      body: "b",
    });
    expect(out.ok).toBe(false);
    expect(urls.some((u) => u.url.includes("n8n.cloud"))).toBe(false);
  });

  it("stays on n8n when the switch is not core", async () => {
    mode = "n8n";
    const { callNow } = await import("../src/lib/n8n-actions");
    await callNow("Ana", "client-1");
    expect(urls.some((u) => u.url.includes("n8n.cloud/webhook/call-now"))).toBe(true);
  });
});
