import { createFileRoute } from "@tanstack/react-router";
import { coreFetch } from "@/lib/core-client";

// Clients -> Contact: AR texts or calls one client now, for the invoices AR ticks (Prince, 15 Dec 2026).
// "preview" only reads (invoices, total, warnings); "send" sends one text or places one Grace call through the backend,
// which keeps every guard (kill switch, live-sending switch, calling hours) and records it in the client's timeline.
const json = (body: unknown, status = 200) =>
  new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json", "Cache-Control": "no-store" },
  });

const CHANNELS = new Set(["sms", "viber", "whatsapp", "email", "voice"]);

export const Route = createFileRoute("/api/manual-contact")({
  server: {
    handlers: {
      POST: async ({ request }) => {
        let body: Record<string, unknown>;
        try {
          body = (await request.json()) as Record<string, unknown>;
        } catch {
          return json({ error: "invalid JSON" }, 400);
        }
        const clientId = String(body["client_id"] ?? "").trim();
        const action = body["action"] === "send" ? "send" : "preview";
        const channel = String(body["channel"] ?? "");
        const sentBy = String(body["sent_by"] ?? "")
          .trim()
          .slice(0, 80);
        const excluded = Array.isArray(body["excluded_invoices"])
          ? (body["excluded_invoices"] as unknown[]).map(String).slice(0, 2000)
          : [];
        if (!clientId) return json({ error: "client_id is required" }, 400);
        if (action === "send" && !CHANNELS.has(channel))
          return json({ error: "Choose a channel." }, 400);
        if (action === "send" && !sentBy)
          return json(
            { error: "Type your name first: every manual contact records who made it." },
            400,
          );
        const base = `/v1/clients/${encodeURIComponent(clientId)}/manual-contact`;
        try {
          const r =
            action === "send"
              ? await coreFetch(base, {
                  method: "POST",
                  body: {
                    channel,
                    excluded_invoices: excluded,
                    confirm_warnings: body["confirm_warnings"] === true,
                  },
                  actor: sentBy,
                  timeoutMs: 60_000,
                })
              : await coreFetch(`${base}/preview`, {
                  method: "POST",
                  body: { excluded_invoices: excluded },
                  actor: sentBy || "dashboard",
                });
          const out = (await r.json().catch(() => ({}))) as Record<string, unknown>;
          if (r.ok) return json(out);
          const detail = out["detail"];
          if (detail && typeof detail === "object") {
            const d = detail as Record<string, unknown>;
            return json(
              {
                error: String(d["message"] ?? "Not sent."),
                code: d["code"],
                warnings: d["warnings"],
              },
              r.status,
            );
          }
          return json(
            { error: typeof detail === "string" ? detail : `backend answered ${r.status}` },
            r.status,
          );
        } catch (err) {
          console.error("[manual-contact] error:", err);
          return json({ error: "Could not reach the backend" }, 502);
        }
      },
    },
  },
});
