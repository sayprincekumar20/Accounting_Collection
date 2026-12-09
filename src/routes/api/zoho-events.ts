// Webhooks from Zoho (Inventory invoices, CRM accounts). PUBLIC (no dashboard login): Zoho cannot sign in, so the
// request must carry ZOHO_EVENTS_SECRET (header x-zoho-secret, or ?secret= for rules that cannot set a header).
// It only relays the event to the backend, which stores it. Nothing here calls Zoho or sends a message.
import { createFileRoute } from "@tanstack/react-router";
import { timingSafeEqual } from "node:crypto";
import { getEnv } from "@/lib/env";
import { coreFetch } from "@/lib/core-client";

const json = (body: unknown, status = 200) =>
  new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json", "Cache-Control": "no-store" },
  });

function sameSecret(given: string, expected: string): boolean {
  const a = Buffer.from(given);
  const b = Buffer.from(expected);
  return a.length === b.length && timingSafeEqual(a, b);
}

export const Route = createFileRoute("/api/zoho-events")({
  server: {
    handlers: {
      POST: async ({ request }) => {
        const expected = (await getEnv("ZOHO_EVENTS_SECRET")) ?? "";
        const url = new URL(request.url);
        const given = request.headers.get("x-zoho-secret") ?? url.searchParams.get("secret") ?? "";
        if (!expected || !sameSecret(given, expected))
          return json({ ok: false, error: "rejected" }, 401);
        try {
          const text = await request.text();
          if (text.length > 1_000_000) return json({ ok: false, error: "too large" }, 413);
          const type = request.headers.get("content-type") ?? "";
          let body: Record<string, unknown>;
          if (type.includes("application/x-www-form-urlencoded")) {
            body = Object.fromEntries(new URLSearchParams(text));
          } else {
            const parsed: unknown = JSON.parse(text || "{}");
            body =
              parsed && typeof parsed === "object" && !Array.isArray(parsed)
                ? (parsed as Record<string, unknown>)
                : {};
          }
          const res = await coreFetch("/v1/zoho/events", {
            method: "POST",
            actor: "zoho",
            body,
            timeoutMs: 15_000,
          });
          const out = (await res.json().catch(() => ({}))) as unknown;
          // 409 = the switch is still on n8n: tell Zoho nothing was taken, so a retry is possible later.
          return json(out, res.status === 409 ? 503 : res.status >= 500 ? 502 : res.status);
        } catch (err) {
          console.warn("[zoho-events] failed:", String(err).slice(0, 120));
          return json({ ok: false, error: "not accepted" }, 502);
        }
      },
    },
  },
});
