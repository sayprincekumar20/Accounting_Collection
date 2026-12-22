import { createFileRoute } from "@tanstack/react-router";
import { coreFetch } from "@/lib/core-client";
import { withResponseCache } from "@/lib/response-cache";

// The problems the reminder engine finds in Zoho for each paying account (no Accounting / Primary contact, no
// mobile, a parent loop, not linked to Zoho CRM...): the reason a client is not in this week's reminder list.
// Read-only: the backend works it out without saving anything.
export const Route = createFileRoute("/api/engine-fix")({
  server: {
    handlers: {
      GET: withResponseCache(async () => {
        try {
          const res = await coreFetch("/v1/engine/contacts-to-fix", {
            method: "GET",
            actor: "dashboard",
            timeoutMs: 60_000,
          });
          if (!res.ok) throw new Error(`backend answered ${res.status}`);
          const j = (await res.json()) as { items?: unknown[] };
          return Response.json(
            { items: j.items ?? [] },
            { headers: { "Cache-Control": "no-store" } },
          );
        } catch (err) {
          console.error("[engine-fix]", err);
          return Response.json(
            { items: [], error: "The reminder engine's checks are unavailable right now." },
            { status: 200, headers: { "Cache-Control": "no-store" } },
          );
        }
      }),
    },
  },
});
