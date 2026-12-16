import { createFileRoute } from "@tanstack/react-router";
import { coreFetch } from "@/lib/core-client";

// The reminder engine's own counters (real sends per channel and day): { counters }.
const json = (body: unknown, status = 200) =>
  new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json", "Cache-Control": "no-store" },
  });

export const Route = createFileRoute("/api/channel-counters")({
  server: {
    handlers: {
      GET: async () => {
        try {
          const res = await coreFetch("/v1/compat/counters", {
            method: "GET",
            actor: "dashboard",
            timeoutMs: 10_000,
          });
          if (!res.ok) return json({ counters: [], error: `backend answered ${res.status}` }, 502);
          const out = (await res.json()) as { counters?: unknown[]; daily_limit?: number };
          return json({ counters: out.counters ?? [], daily_limit: out.daily_limit ?? null });
        } catch (err) {
          console.error("[channel-counters] backend unreachable:", String(err).slice(0, 120));
          return json({ counters: [], error: "The backend could not be reached" }, 502);
        }
      },
    },
  },
});
