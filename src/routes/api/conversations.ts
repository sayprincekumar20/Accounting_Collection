import { createFileRoute } from "@tanstack/react-router";
import { coreFetch } from "@/lib/core-client";

// Messages inbox: one row per client company with a conversation, from the backend.
const json = (body: unknown, status = 200) =>
  new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json", "Cache-Control": "no-store" },
  });
const STATES = new Set(["waiting", "escalated", "drafts", "promised", "failed", "followup"]);
const CHANNELS = new Set(["email", "sms", "viber", "whatsapp", "voice"]);

export const Route = createFileRoute("/api/conversations")({
  server: {
    handlers: {
      GET: async ({ request }) => {
        const q = new URL(request.url).searchParams;
        const out = new URLSearchParams();
        const state = q.get("state") || "";
        const channel = q.get("channel") || "";
        const search = (q.get("q") || "").trim().slice(0, 120);
        if (STATES.has(state)) out.set("state", state);
        if (CHANNELS.has(channel)) out.set("channel", channel);
        if (search) out.set("q", search);
        try {
          const r = await coreFetch(`/v1/conversations?${out}`, {
            method: "GET",
            actor: "dashboard",
          });
          if (!r.ok) return json({ error: `The backend answered ${r.status}` }, 502);
          return json(await r.json());
        } catch (err) {
          console.error("[conversations]", err);
          return json({ error: "The backend could not be reached" }, 502);
        }
      },
    },
  },
});
