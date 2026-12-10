import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { clearSwitchCache } from "../src/lib/core-client";

// No real data, no network: a stand-in backend. Nothing here can message or call anyone.
const CORE = "https://core.example";
type Call = { url: string; init?: RequestInit };
let calls: Call[] = [];
let mode = "n8n";
let backend: (url: string) => Response | Promise<Response>;
const by = (part: string) => calls.filter((c) => c.url.includes(part));
const bodyOf = (c: Call) => JSON.parse(String(c.init?.body));
const headersOf = (c: Call) => c.init?.headers as Record<string, string>;

beforeEach(() => {
  calls = [];
  mode = "n8n";
  backend = () => Response.json({}, { status: 404 });
  clearSwitchCache();
  process.env["CORE_URL"] = CORE;
  process.env["CORE_API_KEY"] = "core-key";
  vi.stubGlobal(
    "fetch",
    vi.fn(async (url: string, init?: RequestInit) => {
      const u = String(url);
      calls.push({ url: u, ...(init ? { init } : {}) });
      if (u === `${CORE}/v1/switches`)
        return Response.json({ items: [{ key: "wave2.statements", mode }] });
      return backend(u);
    }),
  );
});
afterEach(() => {
  vi.unstubAllGlobals();
  delete process.env["CORE_URL"];
  delete process.env["CORE_API_KEY"];
});

type Handlers = Record<string, (c: { request: Request }) => Promise<Response>>;
const handlers = async () =>
  (
    (await import("../src/routes/api/statements.ts")).Route as unknown as {
      options: { server: { handlers: Handlers } };
    }
  ).options.server.handlers;
const get = async () =>
  (await handlers())["GET"]!({ request: new Request("https://dash.example/") });
const getFile = async (id: string) =>
  (await handlers())["GET"]!({ request: new Request(`https://dash.example/?file=${id}`) });
const post = async (payload: unknown) =>
  (await handlers())["POST"]!({
    request: new Request("https://dash.example/", {
      method: "POST",
      body: JSON.stringify(payload),
      headers: { "content-type": "application/json" },
    }),
  });
const REQ = {
  action: "preview",
  client_id: "A___x",
  approved_by: "María Santos",
  excluded_invoices: ["ONGOING TEST", 7, "", "x".repeat(200)],
};

describe("Statement history: the route", () => {
  it("on n8n it returns nothing and does not ask the backend", async () => {
    const res = await (
      await handlers()
    )["GET"]!({
      request: new Request("https://dash.example/?history=A___x"),
    });
    expect(await res.json()).toEqual({ items: [] });
    expect(by("/v1/statements?")).toHaveLength(0);
  });

  it("in core it returns every statement of that one client", async () => {
    mode = "core";
    backend = () =>
      Response.json({
        items: [
          { id: 5, version: 2 },
          { id: 2, version: 1 },
        ],
      });
    const res = await (
      await handlers()
    )["GET"]!({
      request: new Request("https://dash.example/?history=A___x%20B"),
    });
    expect((await res.json()).items).toHaveLength(2);
    expect(by("/v1/statements?client_id=A___x%20B")).toHaveLength(1);
  });
});

describe("Statement preview and confirmation: the route", () => {
  it("on n8n the screen shows nothing new and the backend is not asked for statements", async () => {
    expect(await (await get()).json()).toEqual({ mode: "n8n", latest: [] });
    expect(by("/v1/statements")).toHaveLength(0);
    expect((await post(REQ)).status).toBe(409);
  });

  it("in shadow and core the screen gets the mode, the latest statements and what each customer received", async () => {
    mode = "shadow";
    backend = (u) =>
      u.endsWith("/v1/statements/received")
        ? Response.json({ items: [{ client_id: "A___x", version: 1, channel: "email" }] })
        : Response.json({ items: [{ client_id: "A___x", version: 2 }] });
    expect(await (await get()).json()).toEqual({
      mode: "shadow",
      latest: [{ client_id: "A___x", version: 2 }],
      received: [{ client_id: "A___x", version: 1, channel: "email" }],
    });
    expect(headersOf(by("/v1/statements/latest")[0]!)["X-API-Key"]).toBe("core-key");
  });

  it("a confirmed statement can be downloaded with its proper name, and only by number", async () => {
    mode = "core";
    backend = (u) =>
      u.endsWith("/v1/statements/7/file")
        ? new Response("%PDF-1.4", {
            headers: {
              "Content-Type": "application/pdf",
              "X-File-Name": "ACME%20-%20Statement.pdf",
            },
          })
        : Response.json({}, { status: 404 });
    const ok = await getFile("7");
    expect(ok.status).toBe(200);
    expect(ok.headers.get("Content-Disposition")).toBe(
      "inline; filename*=UTF-8''ACME%20-%20Statement.pdf",
    ); // opens as a preview; the browser's PDF viewer still offers a download
    expect((await getFile("../x")).status).toBe(400);
    mode = "n8n";
    clearSwitchCache();
    expect((await getFile("7")).status).toBe(409);
  });

  it("if the backend cannot be read the buttons are hidden, not broken", async () => {
    mode = "core";
    backend = () => {
      throw new Error("connect ECONNREFUSED");
    };
    expect(await (await get()).json()).toEqual({ mode: "n8n", latest: [] });
  });

  it("a preview is passed through as a PDF with its hash; the acting name and a clean invoice list reach the backend", async () => {
    mode = "shadow";
    backend = () =>
      new Response("%PDF-1.4 test", {
        status: 200,
        headers: { "x-content-hash": "h".repeat(64), "content-type": "application/pdf" },
      });
    const r = await post(REQ);
    expect(r.status).toBe(200);
    expect(r.headers.get("Content-Type")).toBe("application/pdf");
    expect(r.headers.get("X-Content-Hash")).toBe("h".repeat(64));
    expect(await r.text()).toBe("%PDF-1.4 test");
    const c = by("/v1/statements/preview")[0]!;
    expect(decodeURIComponent(headersOf(c)["X-Acting-User"]!)).toBe("María Santos");
    expect(bodyOf(c)).toEqual({
      client_id: "A___x",
      excluded_invoices: ["ONGOING TEST", "7", "x".repeat(80)],
    });
  });

  it("confirming needs the switch on core; in shadow it is refused before the backend is called", async () => {
    mode = "shadow";
    const r = await post({ ...REQ, action: "confirm", expected_hash: "abc" });
    expect(r.status).toBe(409);
    expect(by("/v1/statements/confirm")).toHaveLength(0);
  });

  it("in core a confirmation sends the hash of the preview that was looked at and returns the result", async () => {
    mode = "core";
    backend = () => Response.json({ ok: true, created: true, version: 1, content_hash: "abc" });
    const r = await post({ ...REQ, action: "confirm", expected_hash: "abc" });
    expect(await r.json()).toMatchObject({ ok: true, version: 1 });
    expect(bodyOf(by("/v1/statements/confirm")[0]!)).toMatchObject({
      client_id: "A___x",
      expected_hash: "abc",
    });
  });

  it("a 'changed since the preview' answer is passed on as a 409 with the message", async () => {
    mode = "core";
    backend = () =>
      Response.json(
        {
          detail: { message: "The invoices changed after the preview was made: preview it again." },
        },
        { status: 409 },
      );
    const r = await post({ ...REQ, action: "confirm", expected_hash: "old" });
    expect(r.status).toBe(409);
    expect((await r.json()).error).toContain("preview it again");
  });

  it("bad requests are refused: no name, no client, unknown action", async () => {
    mode = "core";
    expect((await post({ ...REQ, approved_by: " " })).status).toBe(400);
    expect((await post({ ...REQ, client_id: "" })).status).toBe(400);
    expect((await post({ ...REQ, action: "send" })).status).toBe(400);
    expect(by("/v1/statements/")).toHaveLength(0);
  });

  it("an unreachable backend is a 502 with a plain message", async () => {
    mode = "core";
    backend = () => {
      throw new Error("connect ECONNREFUSED");
    };
    const r = await post(REQ);
    expect(r.status).toBe(502);
    expect((await r.json()).error).toContain("not reachable");
  });
});
