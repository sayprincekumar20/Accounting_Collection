// The chat endpoint (audit, 22 Dec 2026): JSON only, the signed-in team in the user name, a time limit on the
// AI model, plain-words errors.
process.env.OPENAI_API_KEY = "sk-test-not-real";
process.env.CORE_URL = "https://core.example";
process.env.CORE_API_KEY = "core-key";
process.env.DASHBOARD_USER = "admin";
process.env.DASHBOARD_PASSWORD = "admin-pass-test";
process.env.DASHBOARD_SESSION_SECRET = "0123456789abcdef0123456789abcdef";
process.env.DASHBOARD_AR_USER = "ar";
process.env.DASHBOARD_AR_PASSWORD = "ar-pass-test";
import { afterEach, describe, expect, it, vi } from "vitest";

vi.mock("../src/lib/tables", () => ({
  RECENT_60_DAYS: { sinceDays: 60, dateColumn: "timestamp" },
  fetchAllDataTableRows: async () => [],
  fetchDataTable: async () => ({ rows: [], truncated: false }),
  clearDataTableCache: () => {},
  truncationHeaders: () => ({}),
}));
const { Route } = await import("../src/routes/api/assistant.chat");
const { authConfig, createSessionToken, SESSION_COOKIE } = await import("../src/lib/auth");
const post = (
  Route as unknown as {
    options: { server: { handlers: { POST: (a: { request: Request }) => Promise<Response> } } };
  }
).options.server.handlers.POST;

async function arCookie() {
  const cfg = authConfig(process.env)!;
  return `${SESSION_COOKIE}=${encodeURIComponent(await createSessionToken(cfg, "ar"))}`;
}
const chat = async (body: unknown, headers: Record<string, string> = {}) => {
  const res = await post({
    request: new Request("https://dash.example/api/assistant/chat", {
      method: "POST",
      headers: { "content-type": "application/json", ...headers },
      body: JSON.stringify(body),
    }),
  });
  return { res, text: res.body ? await res.text() : "" };
};
const sse = (...events: unknown[]) =>
  new Response(events.map((e) => `data: ${JSON.stringify(e)}\n\n`).join("") + "data: [DONE]\n\n", {
    status: 200,
    headers: { "content-type": "text/event-stream" },
  });
const ask = { messages: [{ role: "user", content: "hi" }], user_name: "Ana" };

afterEach(() => vi.unstubAllGlobals());

describe("chat endpoint", () => {
  it("accepts JSON only (a plain form post from another site is refused)", async () => {
    const res = await post({
      request: new Request("https://dash.example/api/assistant/chat", {
        method: "POST",
        headers: { "content-type": "text/plain" },
        body: JSON.stringify(ask),
      }),
    });
    expect(res.status).toBe(415);
  });

  it("records the signed-in team next to the typed name, and limits how long the model may take", async () => {
    const calls: { url: string; init: RequestInit }[] = [];
    vi.stubGlobal(
      "fetch",
      vi.fn(async (url: string, init: RequestInit) => {
        calls.push({ url: String(url), init });
        if (String(url).includes("api.openai.com"))
          return sse({ choices: [{ delta: { content: "Hello" } }] });
        return new Response("{}", { status: 200 });
      }),
    );
    const { text } = await chat(ask, { cookie: await arCookie() });
    expect(text).toContain('"type":"done"');
    const ai = calls.find((c) => c.url.includes("api.openai.com"))!;
    expect(String(ai.init.body)).toContain("User: Ana (AR login)");
    expect(ai.init.signal).toBeInstanceOf(AbortSignal);
  });

  it("explains in plain words when the AI service cannot be reached", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(async (url: string) => {
        if (String(url).includes("api.openai.com")) throw new TypeError("fetch failed");
        return new Response("{}", { status: 200 });
      }),
    );
    const { text } = await chat(ask);
    expect(text).toContain("The AI service could not be reached");
    expect(text).not.toContain("fetch failed");
  });
});
