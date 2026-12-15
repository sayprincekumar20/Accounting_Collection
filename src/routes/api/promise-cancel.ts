import { createFileRoute } from "@tanstack/react-router";
import { coreFetch } from "@/lib/core-client";

// "Cancel promise": AR cancels a wrong or test promise. It stays in the history as cancelled and no longer pauses
// reminders. The person's name is recorded (Prince, 15 Dec 2026).
const json = (body: unknown, status = 200) =>
  new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json", "Cache-Control": "no-store" },
  });

export const Route = createFileRoute("/api/promise-cancel")({
  server: {
    handlers: {
      POST: async ({ request }) => {
        let id = 0;
        let who = "";
        try {
          const body = (await request.json()) as { id?: unknown; cancelled_by?: unknown };
          id = Number(body.id);
          who = String(body.cancelled_by ?? "")
            .trim()
            .slice(0, 80);
        } catch {
          return json({ error: "invalid JSON" }, 400);
        }
        if (!Number.isInteger(id) || id <= 0) return json({ error: "Bad promise number." }, 400);
        if (!who) return json({ error: "Type your name first." }, 400);
        try {
          const r = await coreFetch(`/v1/promises/${id}/cancel`, { method: "POST", actor: who });
          const out = (await r.json().catch(() => ({}))) as { detail?: unknown };
          if (r.ok) return json(out);
          return json(
            { error: typeof out.detail === "string" ? out.detail : `backend answered ${r.status}` },
            r.status,
          );
        } catch (err) {
          console.error("[promise-cancel] error:", err);
          return json({ error: "Could not reach the backend" }, 502);
        }
      },
    },
  },
});
