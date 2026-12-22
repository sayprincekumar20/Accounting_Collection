import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

vi.mock("../src/lib/env", () => ({ getEnv: async (k: string) => process.env[k] }));

import { forwardWebhook, isForwardablePath, isMediaPath } from "../src/lib/webhook-forward";
import { handleAuth } from "../src/lib/auth-gate";

const CORE = "https://core.example";
let calls: { url: string; init: RequestInit }[] = [];
let upstream: () => Response | Promise<Response>;

beforeEach(() => {
  calls = [];
  upstream = () =>
    new Response('{"messages":[]}', { headers: { "content-type": "application/json" } });
  process.env["CORE_URL"] = CORE + "/";
  process.env["CORE_API_KEY"] = "core-key";
  process.env["DASHBOARD_USER"] = "u";
  process.env["DASHBOARD_PASSWORD"] = "p";
  process.env["DASHBOARD_SESSION_SECRET"] = "s".repeat(40);
  vi.stubGlobal(
    "fetch",
    vi.fn(async (url: string, init: RequestInit) => {
      calls.push({ url: String(url), init });
      return upstream();
    }),
  );
});
afterEach(() => {
  vi.unstubAllGlobals();
  for (const k of [
    "CORE_URL",
    "CORE_API_KEY",
    "DASHBOARD_USER",
    "DASHBOARD_PASSWORD",
    "DASHBOARD_SESSION_SECRET",
  ])
    delete process.env[k];
});

const post = (path: string, body = '{"a":1}', headers: Record<string, string> = {}) =>
  new Request(`https://accounting.example${path}`, {
    method: "POST",
    body,
    headers: { "content-type": "application/json", ...headers },
  });

describe("webhook paths", () => {
  it("only the provider webhook paths are forwardable", () => {
    for (const p of [
      "/v1/webhooks/sms",
      "/v1/webhooks/whatsapp",
      "/v1/webhooks/whatsapp/status",
      "/v1/webhooks/voice/end-of-call",
      "/v1/webhooks/voice/callback",
      "/v1/webhooks/voice/tool/record-promise",
      "/v1/webhooks/voice/tool/notify-ar",
      "/v1/webhooks/voice/tool/flag-account",
      "/v1/webhooks/voice/tool/send-statement-email",
    ])
      expect(isForwardablePath(p), p).toBe(true);
    for (const p of [
      "/v1/approvals",
      "/v1/webhooks",
      "/v1/webhooks/",
      "/v1/webhooks/sms/extra",
      "/v1/webhooks/voice/tool/other",
      "/v1/webhooks/../approvals",
      "/v1/compat/tables/conversations",
    ])
      expect(isForwardablePath(p), p).toBe(false);
  });
});

describe("forwarding to the private backend", () => {
  it("passes the Sales Platform's signed event through byte for byte with its signature headers", async () => {
    const body = '{"event":"order.held","order":{"id":"1"}}';
    const res = await forwardWebhook(
      post("/v1/webhooks/sales", body, {
        "content-type": "application/json",
        "x-sales-event": "order.held",
        "x-sales-delivery": "dlv-1",
        "x-sales-timestamp": "1766300000",
        "x-sales-signature": "sha256=abc",
        cookie: "session=secret",
      }),
    );
    expect(res.status).toBe(200);
    const { url, init } = calls[0]!;
    expect(url).toBe(`${CORE}/v1/webhooks/sales`);
    const h = new Headers(init.headers);
    expect(h.get("x-sales-signature")).toBe("sha256=abc");
    expect(h.get("x-sales-timestamp")).toBe("1766300000");
    expect(h.get("x-sales-delivery")).toBe("dlv-1");
    expect(h.get("x-sales-event")).toBe("order.held");
    expect(h.get("x-api-key")).toBeNull();
    expect(h.get("cookie")).toBeNull();
    expect(new TextDecoder().decode(init.body as ArrayBuffer)).toBe(body);
  });

  it("passes path, query, body and the provider's own headers through, and nothing else", async () => {
    const req = post("/v1/webhooks/whatsapp?x=1", "From=a&Body=b", {
      "content-type": "application/x-www-form-urlencoded",
      "x-twilio-signature": "sig",
      "x-vapi-secret": "vs",
      cookie: "session=secret",
      authorization: "Bearer nope",
    });
    const res = await forwardWebhook(req);
    expect(res.status).toBe(200);
    expect(await res.text()).toBe('{"messages":[]}');
    expect(calls).toHaveLength(1);
    const { url, init } = calls[0]!;
    expect(url).toBe(`${CORE}/v1/webhooks/whatsapp?x=1`);
    const h = new Headers(init.headers);
    expect(h.get("x-twilio-signature")).toBe("sig");
    expect(h.get("x-vapi-secret")).toBe("vs");
    expect(h.get("content-type")).toBe("application/x-www-form-urlencoded");
    expect(h.get("cookie")).toBeNull();
    expect(h.get("authorization")).toBeNull();
    expect(h.get("x-api-key")).toBeNull();
    expect(new TextDecoder().decode(init.body as ArrayBuffer)).toBe("From=a&Body=b");
  });

  it("turns Vapi's Bearer authorization into the voice secret, for voice paths only", async () => {
    await forwardWebhook(
      post("/v1/webhooks/voice/end-of-call", "{}", { authorization: "Bearer vs2" }),
    );
    let h = new Headers(calls[0]!.init.headers);
    expect(h.get("x-vapi-secret")).toBe("vs2");
    expect(h.get("authorization")).toBeNull();
    await forwardWebhook(post("/v1/webhooks/sms", "{}", { authorization: "Bearer vs2" }));
    h = new Headers(calls[1]!.init.headers);
    expect(h.get("x-vapi-secret")).toBeNull();
  });

  it("returns the backend's answer and status as it is (so Twilio gets its empty TwiML)", async () => {
    upstream = () =>
      new Response("<Response/>", { status: 200, headers: { "content-type": "text/xml" } });
    const res = await forwardWebhook(post("/v1/webhooks/whatsapp"));
    expect(res.headers.get("content-type")).toBe("text/xml");
    expect(await res.text()).toBe("<Response/>");
    upstream = () => new Response('{"detail":"bad"}', { status: 403 });
    expect((await forwardWebhook(post("/v1/webhooks/sms"))).status).toBe(403);
  });

  it("a path that is not a webhook is refused without calling the backend", async () => {
    const res = await forwardWebhook(post("/v1/approvals"));
    expect(res.status).toBe(404);
    expect(calls).toHaveLength(0);
  });

  it("only POST is forwarded", async () => {
    const res = await forwardWebhook(
      new Request("https://a.example/v1/webhooks/sms", { method: "GET" }),
    );
    expect(res.status).toBe(405);
    expect(calls).toHaveLength(0);
  });

  it("without CORE_URL it says 503, and an unreachable backend says 502 (the provider retries)", async () => {
    upstream = () => {
      throw new Error("connect ECONNREFUSED");
    };
    expect((await forwardWebhook(post("/v1/webhooks/sms"))).status).toBe(502);
    delete process.env["CORE_URL"];
    expect((await forwardWebhook(post("/v1/webhooks/sms"))).status).toBe(503);
  });

  it("a very large body is refused before it is forwarded", async () => {
    const res = await forwardWebhook(post("/v1/webhooks/sms", "x".repeat(2_100_000)));
    expect(res.status).toBe(413);
    expect(calls).toHaveLength(0);
  });
});

describe("the statement PDF links Twilio downloads (GET)", () => {
  const get = (path: string) => new Request(`https://a.example${path}`, { method: "GET" });

  it("only the two PDF link shapes count", () => {
    expect(isMediaPath("/v1/webhooks/media/wa/12-1765000000-abcdef.pdf")).toBe(true);
    expect(isMediaPath("/v1/webhooks/media/statement/12")).toBe(true);
    for (const p of [
      "/v1/webhooks/media/wa/",
      "/v1/webhooks/media/wa/a/b",
      "/v1/webhooks/media/wa/..",
      "/v1/webhooks/media/statement/abc",
      "/v1/webhooks/media/other/1",
    ])
      expect(isMediaPath(p), p).toBe(false);
  });

  it("forwards the GET with its query and nothing else, and returns the PDF", async () => {
    upstream = () => new Response("%PDF-1.4", { headers: { "content-type": "application/pdf" } });
    const res = await forwardWebhook(
      new Request("https://a.example/v1/webhooks/media/statement/12?exp=1&sig=x", {
        method: "GET",
        headers: { cookie: "session=secret" },
      }),
    );
    expect(res.status).toBe(200);
    expect(res.headers.get("content-type")).toBe("application/pdf");
    expect(await res.text()).toBe("%PDF-1.4");
    expect(calls[0]!.url).toBe(`${CORE}/v1/webhooks/media/statement/12?exp=1&sig=x`);
    expect(calls[0]!.init.method).toBe("GET");
    expect(new Headers(calls[0]!.init.headers).get("cookie")).toBeNull();
  });

  it("passes the backend's refusal on (an expired link is 403)", async () => {
    upstream = () => new Response('{"detail":"Link expired or invalid"}', { status: 403 });
    const res = await forwardWebhook(get("/v1/webhooks/media/wa/12-1-bad.pdf"));
    expect(res.status).toBe(403);
  });

  it("POST is not allowed on a PDF link", async () => {
    const res = await forwardWebhook(post("/v1/webhooks/media/wa/12-1-bad.pdf"));
    expect(res.status).toBe(405);
    expect(calls).toHaveLength(0);
  });

  it("needs no dashboard login", async () => {
    expect(await handleAuth(get("/v1/webhooks/media/wa/12-1-bad.pdf"))).toBeNull();
    const other = await handleAuth(get("/v1/webhooks/media/other/1"));
    expect(other && other.status).toBe(303);
  });
});

describe("the login gate", () => {
  it("lets the provider webhooks through without a login, and nothing else under /v1", async () => {
    expect(await handleAuth(post("/v1/webhooks/sms"))).toBeNull();
    expect(await handleAuth(post("/v1/webhooks/voice/end-of-call"))).toBeNull();
    const blocked = await handleAuth(post("/v1/approvals"));
    expect(blocked && blocked.status).toBe(303);
    const sneaky = await handleAuth(post("/v1/webhooks/sms/extra"));
    expect(sneaky && sneaky.status).toBe(303);
  });
});

describe("Zoho Books webhooks for Purchases", () => {
  const PURCHASES = "http://rgf-purchases-prod-api:8000";
  beforeEach(() => {
    process.env["PURCHASES_URL"] = PURCHASES + "/";
  });
  afterEach(() => {
    delete process.env["PURCHASES_URL"];
  });

  it("goes to the Purchases service, not rgf-core, with only its own two headers", async () => {
    const res = await forwardWebhook(
      post("/v1/webhooks/zoho-books?x=1", '{"module":"bills","id":"B1"}', {
        "x-purchases-webhook-token": "tok",
        "x-zoho-webhook-signature": "sig",
        cookie: "session=secret",
        "x-api-key": "nope",
      }),
    );
    expect(res.status).toBe(200);
    expect(calls).toHaveLength(1);
    expect(calls[0]!.url).toBe(`${PURCHASES}/v1/purchases/webhooks/zoho-books?x=1`);
    const h = calls[0]!.init.headers as Headers;
    expect(h.get("x-purchases-webhook-token")).toBe("tok");
    expect(h.get("x-zoho-webhook-signature")).toBe("sig");
    expect(h.get("cookie")).toBeNull();
    expect(h.get("x-api-key")).toBeNull();
    expect(new TextDecoder().decode(calls[0]!.init.body as ArrayBuffer)).toBe(
      '{"module":"bills","id":"B1"}',
    );
  });

  it("without PURCHASES_URL it says 503 and calls nothing", async () => {
    delete process.env["PURCHASES_URL"];
    const res = await forwardWebhook(post("/v1/webhooks/zoho-books"));
    expect(res.status).toBe(503);
    expect(calls).toHaveLength(0);
  });

  it("answers Zoho's GET/HEAD check of the URL with OK, forwards only POST, and needs no dashboard login", async () => {
    const url = "https://accounting.example/v1/webhooks/zoho-books?module=vendors";
    for (const method of ["GET", "HEAD"]) {
      const res = await forwardWebhook(new Request(url, { method }));
      expect(res.status).toBe(200);
      expect(await handleAuth(new Request(url, { method }))).toBeNull();
    }
    expect(calls).toHaveLength(0);
    const put = await forwardWebhook(new Request(url, { method: "PUT", body: "{}" }));
    expect(put.status).toBe(405);
    expect(await handleAuth(post("/v1/webhooks/zoho-books"))).toBeNull();
  });

  it("forwards a large Default Payload (a bill with many lines)", async () => {
    const big = JSON.stringify({ bill: { bill_id: "B1", note: "x".repeat(500_000) } });
    const res = await forwardWebhook(post("/v1/webhooks/zoho-books?module=bills", big));
    expect(res.status).toBe(200);
    expect(calls).toHaveLength(1);
  });
});
