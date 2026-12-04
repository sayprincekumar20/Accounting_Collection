import { createFileRoute } from "@tanstack/react-router";
import { coreConfig, coreFetch } from "@/lib/core-client";

// Draft replies written by the backend reply agent. Read the list, and record Accounting's decision. Nothing here
// sends a message: approving only marks the draft. Answers { configured: false } until CORE_URL / CORE_API_KEY are set.
const json = (body: unknown, status = 200) =>
  new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });

export const Route = createFileRoute("/api/core-drafts")({
  server: {
    handlers: {
      GET: async () => {
        if (!(await coreConfig())) return json({ configured: false, drafts: [] });
        try {
          const res = await coreFetch("/v1/agent/drafts?limit=200", {
            method: "GET",
            actor: "dashboard",
          });
          if (!res.ok) return json({ error: `backend ${res.status}` }, 502);
          return json({ configured: true, ...(await res.json()) });
        } catch {
          return json({ error: "backend not reachable" }, 502);
        }
      },
      PATCH: async ({ request }) => {
        const body = (await request.json().catch(() => ({}))) as {
          id?: number;
          status?: string;
          actor?: string;
        };
        if (!Number.isInteger(body.id) || !["approved", "rejected"].includes(String(body.status)))
          return json({ error: "id and status (approved or rejected) required" }, 400);
        try {
          const res = await coreFetch(`/v1/agent/drafts/${body.id}`, {
            method: "PATCH",
            actor: body.actor?.trim() || "dashboard",
            body: { status: body.status },
          });
          return json(await res.json().catch(() => ({})), res.status);
        } catch {
          return json({ error: "backend not reachable" }, 502);
        }
      },
    },
  },
});
