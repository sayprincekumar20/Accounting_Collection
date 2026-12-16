import { createFileRoute } from "@tanstack/react-router";
import { coreFetch } from "@/lib/core-client";

// Call follow-ups, "Done": AR handled the client another way (paid, answered by email). The backend records who and
// why and the follow-up closes; nothing is sent (Prince, 16 Dec 2026).
const json = (body: unknown, status = 200) =>
  new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json", "Cache-Control": "no-store" },
  });

export const Route = createFileRoute("/api/followup-done")({
  server: {
    handlers: {
      POST: async ({ request }) => {
        let id = 0;
        let who = "";
        let note = "";
        try {
          const body = (await request.json()) as {
            queue_id?: unknown;
            done_by?: unknown;
            note?: unknown;
          };
          id = Number(body.queue_id);
          who = String(body.done_by ?? "")
            .trim()
            .slice(0, 80);
          note = String(body.note ?? "")
            .trim()
            .slice(0, 500);
        } catch {
          return json({ error: "invalid JSON" }, 400);
        }
        if (!Number.isInteger(id) || id <= 0) return json({ error: "Bad follow-up number." }, 400);
        if (!who) return json({ error: "Type your name first." }, 400);
        try {
          const r = await coreFetch(`/v1/followups/${id}/done`, {
            method: "POST",
            actor: who,
            body: { note },
          });
          const out = (await r.json().catch(() => ({}))) as { detail?: unknown };
          if (r.ok) return json(out);
          return json(
            { error: typeof out.detail === "string" ? out.detail : `backend answered ${r.status}` },
            r.status,
          );
        } catch (err) {
          console.error("[followup-done] error:", err);
          return json({ error: "Could not reach the backend" }, 502);
        }
      },
    },
  },
});
