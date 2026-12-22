// The dashboard's assistant memory routes: the owner comes from the session only, ids are checked, destructive
// calls need their confirmation, and a backend failure is a clear 503.
process.env.CORE_URL = "https://core.example";
process.env.CORE_API_KEY = "core-key";
process.env.DASHBOARD_USER = "admin";
process.env.DASHBOARD_PASSWORD = "admin-pass-test";
process.env.DASHBOARD_SESSION_SECRET = "0123456789abcdef0123456789abcdef";
process.env.DASHBOARD_AR_USER = "ar";
process.env.DASHBOARD_AR_PASSWORD = "ar-pass-test";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

const { authConfig, createSessionToken, SESSION_COOKIE } = await import("../src/lib/auth");
type H = Record<
  string,
  (a: { request: Request; params: Record<string, string> }) => Promise<Response>
>;
const handlers = async (file: string) =>
  (
    (await import(`../src/routes/api/${file}`)) as {
      Route: { options: { server: { handlers: H } } };
    }
  ).Route.options.server.handlers;

const CID = "0b6f6a8e-6a4e-4a43-9a3d-1b8a2b1e0c11";
let calls: { url: string; method: string; headers: Headers; body: unknown }[];
let status: number;

beforeEach(() => {
  calls = [];
  status = 200;
  vi.stubGlobal(
    "fetch",
    vi.fn(async (url: string, init: RequestInit) => {
      calls.push({
        url: String(url),
        method: String(init.method),
        headers: new Headers(init.headers),
        body: init.body ? JSON.parse(String(init.body)) : undefined,
      });
      return new Response(
        JSON.stringify(status === 200 ? { ok: true, items: [] } : { detail: "x" }),
        { status },
      );
    }),
  );
});
afterEach(() => vi.unstubAllGlobals());

async function req(method: string, url: string, team: "ar" | "admin" | null = "ar", body?: unknown, extra: Record<string, string> = {}) {
  const headers: Record<string, string> = { "content-type": "application/json", ...extra };
  if (team) {
    const cfg = authConfig(process.env)!;
    headers["cookie"] = `${SESSION_COOKIE}=${encodeURIComponent(await createSessionToken(cfg, team))}`;
  }
  return new Request(`https://dash.example${url}`, { method, headers, ...(body ? { body: JSON.stringify(body) } : {}) });
} // prettier-ignore

describe("assistant memory routes", () => {
  it("send the owner from the session, never the owner the browser claims", async () => {
    const h = await handlers("assistant.conversations.ts");
    const r = await h["GET"]!({
      request: await req("GET", "/api/assistant/conversations", "ar", undefined, {
        "X-Owner-Id": "admin",
        "X-Owner-Role": "admin",
        "x-assistant-user": "Ana",
      }),
      params: {},
    });
    expect(r.status).toBe(200);
    const sent = calls[0]!;
    expect(sent.url).toBe("https://core.example/v1/assistant/conversations?status=active");
    expect(sent.headers.get("X-Owner-Id")).toBe("ar");
    expect(sent.headers.get("X-Owner-Role")).toBe("member");
    expect(decodeURIComponent(sent.headers.get("X-Acting-User")!)).toBe("Ana (AR login)");
  });

  it("refuse without a session", async () => {
    const h = await handlers("assistant.conversations.ts");
    const r = await h["GET"]!({
      request: await req("GET", "/api/assistant/conversations", null),
      params: {},
    });
    expect(r.status).toBe(401);
    expect(calls).toHaveLength(0);
  });

  it("search goes to the search endpoint", async () => {
    const h = await handlers("assistant.conversations.ts");
    await h["GET"]!({
      request: await req("GET", "/api/assistant/conversations?q=Acme"),
      params: {},
    });
    expect(calls[0]!.url).toBe("https://core.example/v1/assistant/search?q=Acme&status=all");
  });

  it("Clear all history needs confirm=true", async () => {
    const h = await handlers("assistant.conversations.ts");
    const no = await h["DELETE"]!({
      request: await req("DELETE", "/api/assistant/conversations"),
      params: {},
    });
    expect(no.status).toBe(400);
    expect(calls).toHaveLength(0);
    await h["DELETE"]!({
      request: await req("DELETE", "/api/assistant/conversations?confirm=true"),
      params: {},
    });
    expect(calls[0]!.method).toBe("DELETE");
    expect(calls[0]!.url).toBe("https://core.example/v1/assistant/conversations?confirm=true");
  });

  it("a malformed conversation id never reaches the backend", async () => {
    const h = await handlers("assistant.conversations.$id.ts");
    const r = await h["DELETE"]!({
      request: await req("DELETE", "/api/assistant/conversations/../business-memory/1"),
      params: { id: "../business-memory/1" },
    });
    expect(r.status).toBe(404);
    expect(calls).toHaveLength(0);
  });

  it("rename and archive pass only the allowed fields", async () => {
    const h = await handlers("assistant.conversations.$id.ts");
    await h["PATCH"]!({
      request: await req("PATCH", `/api/assistant/conversations/${CID}`, "ar", { title: "Acme", status: "archived", owner_id: "admin" }),
      params: { id: CID },
    }); // prettier-ignore
    expect(calls[0]!.body).toEqual({ title: "Acme", status: "archived" });
  });

  it("a backend failure is a clear 503", async () => {
    status = 500;
    const h = await handlers("assistant.conversations.ts");
    const r = await h["GET"]!({
      request: await req("GET", "/api/assistant/conversations"),
      params: {},
    });
    expect(r.status).toBe(503);
    expect(((await r.json()) as { error: string }).error).toMatch(/unavailable right now/);
  });

  it("memory reset sends one conversation or all of this login", async () => {
    const h = await handlers("assistant.memory-reset.ts");
    await h["POST"]!({ request: await req("POST", "/api/assistant/memory-reset", "ar", { conversation_id: CID }), params: {} }); // prettier-ignore
    await h["POST"]!({
      request: await req("POST", "/api/assistant/memory-reset", "ar", {}),
      params: {},
    });
    expect(calls.map((c) => c.body)).toEqual([{ conversation_id: CID }, {}]);
  });

  it("the admin login is sent as admin, so only it can change business memory", async () => {
    const h = await handlers("assistant.business-memory.ts");
    await h["POST"]!({ request: await req("POST", "/api/assistant/business-memory", "admin", { title: "Terms", content: "Net 30" }), params: {} }); // prettier-ignore
    expect(calls[0]!.headers.get("X-Owner-Role")).toBe("admin");
  });
});
