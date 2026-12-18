import { createFileRoute } from "@tanstack/react-router";
import { withResponseCache } from "@/lib/response-cache";
import { coreFetch } from "@/lib/core-client";

// The reminder engine's queue for this cycle: { queue, truncated }, newest first.
const json = (body: unknown, status = 200) =>
  new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json", "Cache-Control": "no-store" },
  });

export const Route = createFileRoute("/api/reminder-queue-list")({
  server: {
    handlers: {
      GET: withResponseCache(async () => {
        try {
          const res = await coreFetch("/v1/compat/queue", {
            method: "GET",
            actor: "dashboard",
            timeoutMs: 20_000,
          });
          if (!res.ok)
            return json(
              { queue: [], truncated: false, error: `backend answered ${res.status}` },
              502,
            );
          const out = (await res.json()) as { queue?: unknown[] };
          return json({ queue: out.queue ?? [], truncated: false });
        } catch (err) {
          console.error("[reminder-queue-list] backend unreachable:", String(err).slice(0, 120));
          return json(
            { queue: [], truncated: false, error: "The backend could not be reached" },
            502,
          );
        }
      }),
    },
  },
});
