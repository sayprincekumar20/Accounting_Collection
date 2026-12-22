// SERVER-ONLY. Provider webhooks (Telerivet SMS and Viber, Twilio WhatsApp, Vapi voice, the RGF Sales Platform) arrive on the public dashboard
// address and are passed, untouched, to the private backend, which checks each provider's own secret or signature.
// Only the exact webhook paths are forwarded, only POST, and only the headers the providers use: the dashboard's
// cookies, login and the backend's API key never travel with them. Nothing here sends a message.
import { coreConfig } from "./core-client";
import { getEnv } from "./env";

const PATHS = new Set([
  "/v1/webhooks/sms",
  "/v1/webhooks/whatsapp",
  "/v1/webhooks/whatsapp/status",
  "/v1/webhooks/voice/end-of-call",
  "/v1/webhooks/voice/callback",
  "/v1/webhooks/voice/tool/record-promise",
  "/v1/webhooks/voice/tool/notify-ar",
  "/v1/webhooks/voice/tool/flag-account",
  "/v1/webhooks/voice/tool/send-statement-email",
  "/v1/webhooks/sales",
]);
const FORWARDED_HEADERS = [
  "content-type",
  "x-twilio-signature",
  "x-vapi-secret",
  // the Sales Platform's signed events (the backend checks the signature over the untouched body)
  "x-sales-event",
  "x-sales-delivery",
  "x-sales-timestamp",
  "x-sales-signature",
];
const MAX_BYTES = 2_000_000;

// Zoho Books Workflow Rule webhooks for Purchases go to the separate private rgf-purchases service (PURCHASES_URL),
// not to rgf-core. Only its own two headers travel: the custom token header and Zoho's signature.
const PURCHASES_PATH = "/v1/webhooks/zoho-books";
const PURCHASES_TARGET = "/v1/purchases/webhooks/zoho-books";
const PURCHASES_HEADERS = ["content-type", "x-purchases-webhook-token", "x-zoho-webhook-signature"];

async function forwardToPurchases(request: Request, url: URL): Promise<Response> {
  // Zoho checks the URL when a webhook is saved; a GET or HEAD check gets a plain OK and reaches nothing.
  if (request.method === "GET" || request.method === "HEAD") return plain(200, "OK");
  if (request.method !== "POST") return plain(405, "Method not allowed");
  const base = (await getEnv("PURCHASES_URL"))?.trim().replace(/\/+$/, "");
  if (!base) return plain(503, "Purchases not configured");
  const body = await request.arrayBuffer();
  // Zoho's Default Payload is the whole record: a bill with many lines is several hundred KB.
  if (body.byteLength > MAX_BYTES) return plain(413, "Too large");
  const headers = new Headers();
  for (const name of PURCHASES_HEADERS) {
    const value = request.headers.get(name);
    if (value) headers.set(name, value);
  }
  try {
    // Zoho waits at most 10 seconds: the service only queues the event and answers at once.
    const res = await fetch(`${base}${PURCHASES_TARGET}${url.search}`, {
      method: "POST",
      headers,
      body,
      signal: AbortSignal.timeout(8_000),
    });
    const out = new Headers();
    const type = res.headers.get("content-type");
    if (type) out.set("Content-Type", type);
    return new Response(await res.arrayBuffer(), { status: res.status, headers: out });
  } catch (err) {
    console.error("[webhook-forward] purchases unreachable:", String(err).slice(0, 120));
    return plain(502, "Purchases not reachable");
  }
}

// The statement PDF links WhatsApp's provider downloads (GET, no body): the backend checks each link's signature.
const MEDIA = [
  /^\/v1\/webhooks\/media\/wa\/[A-Za-z0-9._-]+$/,
  /^\/v1\/webhooks\/media\/statement\/\d+$/,
];
export const isMediaPath = (path: string) =>
  !path.includes("..") && MEDIA.some((re) => re.test(path));

export const isForwardablePath = (path: string) => PATHS.has(path) || path === PURCHASES_PATH;

const plain = (status: number, text: string) =>
  new Response(text, { status, headers: { "Content-Type": "text/plain; charset=utf-8" } });

export async function forwardWebhook(request: Request): Promise<Response> {
  const url = new URL(request.url);
  if (url.pathname === PURCHASES_PATH) return forwardToPurchases(request, url);
  const media = isMediaPath(url.pathname);
  if (!media && !isForwardablePath(url.pathname)) return plain(404, "Not found");
  if (request.method !== (media ? "GET" : "POST")) return plain(405, "Method not allowed");
  const cfg = await coreConfig();
  if (!cfg) return plain(503, "Backend not configured");
  if (media) {
    try {
      const res = await fetch(`${cfg.url}${url.pathname}${url.search}`, {
        method: "GET",
        signal: AbortSignal.timeout(20_000),
      });
      const out = new Headers();
      const type = res.headers.get("content-type");
      if (type) out.set("Content-Type", type);
      return new Response(await res.arrayBuffer(), { status: res.status, headers: out });
    } catch (err) {
      console.error("[webhook-forward] backend unreachable:", String(err).slice(0, 120));
      return plain(502, "Backend not reachable");
    }
  }
  const body = await request.arrayBuffer();
  if (body.byteLength > MAX_BYTES) return plain(413, "Too large");
  const headers = new Headers();
  for (const name of FORWARDED_HEADERS) {
    const value = request.headers.get(name);
    if (value) headers.set(name, value);
  }
  // Vapi's newer "Authorization" setting sends the secret as a Bearer token: pass it on as the voice secret only.
  const bearer = /^Bearer\s+(.+)$/i.exec(request.headers.get("authorization") ?? "")?.[1]?.trim();
  if (bearer && !headers.has("x-vapi-secret") && url.pathname.startsWith("/v1/webhooks/voice/"))
    headers.set("x-vapi-secret", bearer);
  try {
    const res = await fetch(`${cfg.url}${url.pathname}${url.search}`, {
      method: "POST",
      headers,
      body,
      signal: AbortSignal.timeout(10_000),
    });
    const out = new Headers();
    const type = res.headers.get("content-type");
    if (type) out.set("Content-Type", type);
    return new Response(await res.arrayBuffer(), { status: res.status, headers: out });
  } catch (err) {
    console.error("[webhook-forward] backend unreachable:", String(err).slice(0, 120));
    return plain(502, "Backend not reachable");
  }
}
