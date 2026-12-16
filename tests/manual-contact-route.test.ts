import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

// Clients -> Contact goes to the backend: preview reads, send records who sent it; Cancel promise records who.
const CORE = "https://core.test";
type H = { POST: (c: { request: Request }) => Promise<Response> };
const handlers = async (name: string) =>
  (
    (await import(`../src/routes/api/${name}.ts`)).Route as unknown as {
      options: { server: { handlers: H } };
    }
  ).options.server.handlers;
const call = async (name: string, body: unknown) =>
  (await handlers(name)).POST({
    request: new Request(`https://x/api/${name}`, { method: "POST", body: JSON.stringify(body) }),
  });
const reply = (body: unknown, status = 200) => new Response(JSON.stringify(body), { status });

beforeEach(() => {
  process.env["CORE_URL"] = CORE;
  process.env["CORE_API_KEY"] = "core-key";
});
afterEach(() => {
  vi.unstubAllGlobals();
  delete process.env["CORE_URL"];
  delete process.env["CORE_API_KEY"];
});

describe("POST /api/manual-contact", () => {
  it("preview asks the backend for the invoices and sends nothing", async () => {
    const f = vi.fn(async () => reply({ total: 10 }));
    vi.stubGlobal("fetch", f);
    expect(await (await call("manual-contact", { client_id: "ACME___a@x.com" })).json()).toEqual({
      total: 10,
    });
    const [url, init] = f.mock.calls[0] as unknown as [string, RequestInit];
    expect(url).toBe(`${CORE}/v1/clients/ACME___a%40x.com/manual-contact/preview`);
    expect(JSON.parse(String(init.body))).toEqual({ excluded_invoices: [] });
  });

  it("send passes the channel, the unticked invoices, the confirmation and the person", async () => {
    const f = vi.fn(async () => reply({ result: "SENT", message: "SMS sent." }));
    vi.stubGlobal("fetch", f);
    const body = { client_id: "ACME___a@x.com", action: "send", channel: "sms", excluded_invoices: ["1"],
                   confirm_warnings: true, sent_by: "Ana" }; // prettier-ignore
    expect((await (await call("manual-contact", body)).json()).result).toBe("SENT");
    const [url, init] = f.mock.calls[0] as unknown as [string, RequestInit];
    expect(url).toBe(`${CORE}/v1/clients/ACME___a%40x.com/manual-contact`);
    expect(JSON.parse(String(init.body))).toEqual({
      channel: "sms",
      excluded_invoices: ["1"],
      confirm_warnings: true,
    });
    expect((init.headers as Record<string, string>)["X-Acting-User"]).toBe("Ana");
  });

  it("refuses to send without a name or a channel, and passes the backend's reason on", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(async () => reply({ detail: { code: "KILL_ALL", message: "Not sent: kill" } }, 409)),
    );
    expect(
      (await call("manual-contact", { client_id: "A", action: "send", channel: "sms" })).status,
    ).toBe(400);
    expect(
      (
        await call("manual-contact", {
          client_id: "A",
          action: "send",
          channel: "fax",
          sent_by: "Ana",
        })
      ).status,
    ).toBe(400);
    const r = await call("manual-contact", {
      client_id: "A",
      action: "send",
      channel: "sms",
      sent_by: "Ana",
    });
    expect(r.status).toBe(409);
    expect(await r.json()).toMatchObject({ error: "Not sent: kill", code: "KILL_ALL" });
  });
});

describe("POST /api/promise-cancel", () => {
  it("cancels with the person's name, and needs one", async () => {
    const f = vi.fn(async () => reply({ id: 7, status: "cancelled" }));
    vi.stubGlobal("fetch", f);
    expect((await call("promise-cancel", { id: 7 })).status).toBe(400);
    expect(
      (await (await call("promise-cancel", { id: 7, cancelled_by: "Ana" })).json()).status,
    ).toBe("cancelled");
    const [url, init] = f.mock.calls[0] as unknown as [string, RequestInit];
    expect(url).toBe(`${CORE}/v1/promises/7/cancel`);
    expect((init.headers as Record<string, string>)["X-Acting-User"]).toBe("Ana");
  });
});

describe("POST /api/followup-done", () => {
  it("closes a call follow-up with the person's name and the reason, and needs a name", async () => {
    const f = vi.fn(async () => reply({ queue_id: 7, done_by: "Ana" }));
    vi.stubGlobal("fetch", f);
    expect((await call("followup-done", { queue_id: 7 })).status).toBe(400);
    const r = await call("followup-done", { queue_id: 7, done_by: "Ana", note: "Paid" });
    expect((await r.json()).done_by).toBe("Ana");
    const [url, init] = f.mock.calls[0] as unknown as [string, RequestInit];
    expect(url).toBe(`${CORE}/v1/followups/7/done`);
    expect((init.headers as Record<string, string>)["X-Acting-User"]).toBe("Ana");
    expect(JSON.parse(String(init.body))).toEqual({ note: "Paid" });
  });
});
