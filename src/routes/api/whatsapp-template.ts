import { createFileRoute } from "@tanstack/react-router";
import { coreFetch } from "@/lib/core-client";

// 'Send overdue reminder template': the new backend sends the approved WhatsApp template with the client's latest
// confirmed statement PDF through Twilio, and records it in the client's conversation. No n8n.
const json = (body: unknown, status = 200) =>
  new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json", "Cache-Control": "no-store" },
  });

export const Route = createFileRoute("/api/whatsapp-template")({
  server: {
    handlers: {
      POST: async ({ request }) => {
        let clientId = "";
        let sentBy = "";
        try {
          const body = (await request.json()) as { client_id?: string; sent_by?: string };
          clientId = String(body.client_id || "").trim();
          sentBy = String(body.sent_by || "").slice(0, 80);
        } catch {
          return json({ error: "invalid JSON" }, 400);
        }
        if (!clientId) return json({ error: "client_id is required" }, 400);
        // A bare phone number is not a client_id (the template is filled from the client's statement).
        if (/^\+?\d{8,}$/.test(clientId))
          return json(
            {
              ok: false,
              error:
                "This WhatsApp number is not linked to a client, so the template cannot be filled in.",
            },
            400,
          );
        try {
          const r = await coreFetch(
            `/v1/clients/${encodeURIComponent(clientId)}/whatsapp-template`,
            {
              method: "POST",
              body: { sent_by: sentBy },
              actor: sentBy || "dashboard",
            },
          );
          const out = (await r.json().catch(() => ({}))) as {
            ok?: boolean;
            note?: string;
            detail?: unknown;
          };
          if (r.ok && out.ok) return json({ ok: true, note: out.note || "Template sent." });
          const why = typeof out.detail === "string" ? out.detail : `backend answered ${r.status}`;
          return json({ ok: false, note: `Not sent: ${why}` });
        } catch (err) {
          console.error("[whatsapp-template] error:", err);
          return json({ ok: false, error: "Could not reach the backend" }, 502);
        }
      },
    },
  },
});
