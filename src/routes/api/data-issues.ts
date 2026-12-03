// Data issues for the Contacts to Fix page: asks the backend's read-only data-quality check (duplicate accounts,
// spelling variants, split parents, bad numbers, shared contacts). Nothing here calls Zoho or changes anything.
import { createFileRoute } from "@tanstack/react-router";
import { coreFetch } from "@/lib/core-client";

const json = (body: unknown, status = 200) =>
  new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json", "Cache-Control": "no-store" },
  });

export const Route = createFileRoute("/api/data-issues")({
  server: {
    handlers: {
      GET: async () => {
        try {
          const res = await coreFetch("/v1/data-quality", {
            method: "GET",
            actor: "dashboard",
            timeoutMs: 25_000,
          });
          if (!res.ok) return json({ error: `backend ${res.status}` }, 502);
          return json(await res.json());
        } catch (err) {
          console.warn("[data-issues] failed:", String(err).slice(0, 120));
          return json({ error: "backend not reachable" }, 502);
        }
      },
    },
  },
});
