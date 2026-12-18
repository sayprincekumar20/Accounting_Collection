import { createFileRoute } from "@tanstack/react-router";
import { coreFetch } from "@/lib/core-client";

// To do -> Calls: clients who called Grace's AR number back (GET), and "Done" once AR called them (POST). Sends nothing.
const json = (body: unknown, status = 200) =>
  new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json", "Cache-Control": "no-store" },
  });

export const Route = createFileRoute("/api/callbacks")({
  server: {
    handlers: {
      GET: async () => {
        try {
          const r = await coreFetch("/v1/callbacks", { method: "GET", actor: "dashboard" });
          if (!r.ok) return json({ error: `The backend answered ${r.status}` }, 502);
          return json(await r.json());
        } catch (err) {
          console.error("[callbacks]", err);
          return json({ error: "The backend could not be reached" }, 502);
        }
      },
      POST: async ({ request }) => {
        let phone = "";
        let who = "";
        try {
          const body = (await request.json()) as { phone?: unknown; done_by?: unknown };
          phone = String(body.phone ?? "").replace(/\D/g, "");
          who = String(body.done_by ?? "")
            .trim()
            .slice(0, 80);
        } catch {
          return json({ error: "invalid JSON" }, 400);
        }
        if (!phone || phone.length > 15) return json({ error: "Bad phone number." }, 400);
        if (!who) return json({ error: "Type your name first." }, 400);
        try {
          const r = await coreFetch(`/v1/callbacks/${phone}/done`, { method: "POST", actor: who });
          const out = (await r.json().catch(() => ({}))) as { detail?: unknown };
          if (r.ok) return json(out);
          return json(
            { error: typeof out.detail === "string" ? out.detail : `backend answered ${r.status}` },
            r.status,
          );
        } catch (err) {
          console.error("[callbacks] done:", err);
          return json({ error: "Could not reach the backend" }, 502);
        }
      },
    },
  },
});
