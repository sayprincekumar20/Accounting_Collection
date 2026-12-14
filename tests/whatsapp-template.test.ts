import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

// The 'Send overdue reminder template' button goes to the new backend, which sends the approved template through
// Twilio with the latest statement PDF. n8n is not involved.
const CORE = "https://core.test";
type H = { POST: (c: { request: Request }) => Promise<Response> };
const handlers = async () =>
  (
    (await import("../src/routes/api/whatsapp-template")).Route as unknown as {
      options: { server: { handlers: H } };
    }
  ).options.server.handlers;
const post = (body: unknown) =>
  new Request("https://x/api/whatsapp-template", { method: "POST", body: JSON.stringify(body) });
const call = async (body: unknown) => (await handlers()).POST({ request: post(body) });

describe("POST /api/whatsapp-template (backend)", () => {
  beforeEach(() => {
    process.env["CORE_URL"] = CORE;
    process.env["CORE_API_KEY"] = "core-key";
  });
  afterEach(() => {
    vi.unstubAllGlobals();
    delete process.env["CORE_URL"];
    delete process.env["CORE_API_KEY"];
  });

  it("asks the backend to send it, with who pressed the button", async () => {
    const fetchMock = vi.fn(
      async () =>
        new Response(JSON.stringify({ ok: true, note: "Template sent." }), { status: 200 }),
    );
    vi.stubGlobal("fetch", fetchMock);
    const r = await (await call({ client_id: "ACME___a@x.com", sent_by: "Prince" })).json();
    expect(r).toMatchObject({ ok: true, note: "Template sent." });
    const [url, init] = fetchMock.mock.calls[0] as unknown as [string, RequestInit];
    expect(url).toBe(`${CORE}/v1/clients/ACME___a%40x.com/whatsapp-template`);
    expect(JSON.parse(String(init.body))).toEqual({ sent_by: "Prince" });
    expect(url).not.toContain("n8n");
  });

  it("shows the backend's reason when it cannot send", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(
        async () =>
          new Response(JSON.stringify({ detail: "No statement from the last 8 days." }), {
            status: 409,
          }),
      ),
    );
    const r = await (await call({ client_id: "A___a" })).json();
    expect(r.ok).toBe(false);
    expect(r.note).toContain("No statement");
  });

  it("refuses a phone number instead of a client_id", async () => {
    const fetchMock = vi.fn();
    vi.stubGlobal("fetch", fetchMock);
    const res = await call({ client_id: "639171234567" });
    expect(res.status).toBe(400);
    expect(fetchMock).not.toHaveBeenCalled();
  });
});
