import { createFileRoute } from "@tanstack/react-router";
import { coreFetch } from "@/lib/core-client";

// One client's whole conversation from the backend (by company, never by phone or name), and dismissing an AI draft.
const json = (body: unknown, status = 200) =>
  new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json", "Cache-Control": "no-store" },
  });
const CHANNELS = new Set(["email", "sms", "viber", "whatsapp", "voice"]);

export const Route = createFileRoute("/api/client-conversation")({
  server: {
    handlers: {
      GET: async ({ request }) => {
        const q = new URL(request.url).searchParams;
        const id = q.get("client_id") || "";
        if (!id) return json({ error: "client_id is required" }, 400);
        const channel = q.get("channel") || "";
        const path =
          `/v1/clients/${encodeURIComponent(id)}/timeline` +
          (CHANNELS.has(channel) ? `?channel=${channel}` : "");
        try {
          const r = await coreFetch(path, { method: "GET", actor: "dashboard" });
          if (!r.ok) return json({ error: `The backend answered ${r.status}` }, 502);
          return json(await r.json());
        } catch (err) {
          console.error("[client-conversation]", err);
          return json({ error: "The backend could not be reached" }, 502);
        }
      },
      POST: async ({ request }) => {
        const body = (await request.json().catch(() => ({}))) as {
          draft_id?: unknown;
          action?: unknown;
          by?: unknown;
          client_id?: unknown;
          outcome?: unknown;
          note?: unknown;
          promise_date?: unknown;
        };
        if (body.action === "manual-call") {
          // AR called the client by hand: saved in the conversation and call history; nothing is sent.
          const id = String(body.client_id || "");
          if (!id) return json({ error: "client_id is required" }, 400);
          try {
            const r = await coreFetch(`/v1/clients/${encodeURIComponent(id)}/manual-call`, {
              method: "POST",
              actor: String(body.by || "AR").slice(0, 80),
              body: {
                outcome: body.outcome,
                note: String(body.note || "").slice(0, 1000),
                ...(body.promise_date ? { promise_date: body.promise_date } : {}),
              },
            });
            return json(await r.json().catch(() => ({})), r.ok ? 201 : r.status);
          } catch (err) {
            console.error("[client-conversation] manual call", err);
            return json({ error: "The backend could not be reached" }, 502);
          }
        }
        const id = Number(body.draft_id);
        if (!Number.isInteger(id) || id <= 0 || body.action !== "dismiss")
          return json({ error: "draft_id and action 'dismiss' are required" }, 400);
        try {
          const r = await coreFetch(`/v1/agent/drafts/${id}/review`, {
            method: "POST",
            actor: String(body.by || "AR").slice(0, 80),
            body: { status: "rejected" },
          });
          return json(await r.json().catch(() => ({})), r.ok ? 200 : r.status);
        } catch (err) {
          console.error("[client-conversation] dismiss", err);
          return json({ error: "The backend could not be reached" }, 502);
        }
      },
    },
  },
});
