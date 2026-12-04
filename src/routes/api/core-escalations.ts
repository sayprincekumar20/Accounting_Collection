import { createFileRoute } from "@tanstack/react-router";
import { coreConfig, coreFetch } from "@/lib/core-client";

// Escalations stored by the backend (replaces the Cliq post: they are only shown here). Read-only list plus a
// status change. Answers { configured: false } until CORE_URL / CORE_API_KEY are set.
const json = (body: unknown, status = 200) =>
  new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });

export const Route = createFileRoute("/api/core-escalations")({
  server: {
    handlers: {
      GET: async ({ request }) => {
        if (!(await coreConfig())) return json({ configured: false, escalations: [] });
        const status = new URL(request.url).searchParams.get("status");
        const q = status && /^(open|in_progress|resolved)$/.test(status) ? `?status=${status}` : "";
        try {
          const res = await coreFetch(`/v1/escalations${q}`, { method: "GET", actor: "dashboard" });
          if (!res.ok) return json({ error: `backend ${res.status}` }, 502);
          return json({ configured: true, ...(await res.json()) });
        } catch {
          return json({ error: "backend not reachable" }, 502);
        }
      },
      PATCH: async ({ request }) => {
        const body = (await request.json().catch(() => ({}))) as {
          ref?: string;
          status?: string;
          assigned_to?: string;
          actor?: string;
        };
        if (!body.ref || !/^[\w.-]{1,120}$/.test(body.ref))
          return json({ error: "ref required" }, 400);
        try {
          const res = await coreFetch(`/v1/escalations/${encodeURIComponent(body.ref)}`, {
            method: "PATCH",
            actor: body.actor?.trim() || "dashboard",
            body: { status: body.status, assigned_to: body.assigned_to },
          });
          return json(await res.json().catch(() => ({})), res.status);
        } catch {
          return json({ error: "backend not reachable" }, 502);
        }
      },
    },
  },
});
