import { createFileRoute } from "@tanstack/react-router";
import { badRequest, dvEngine } from "@/lib/dv-engine";

// Document Verification > Logs: proxied to the engine's GET /v1/logs and /v1/logs/health.
// Only the known filters are passed on.
const FILTERS = [
  "level",
  "min_level",
  "component",
  "event",
  "q",
  "job_id",
  "account_id",
  "batch_id",
  "since",
  "until",
  "before_id",
  "limit",
];

export const Route = createFileRoute("/api/dv-logs")({
  server: {
    handlers: {
      GET: async ({ request }) => {
        const src = new URL(request.url).searchParams;
        if (src.get("view") === "health") return dvEngine("/v1/logs/health");
        const q = new URLSearchParams();
        for (const k of FILTERS) {
          const v = src.get(k);
          if (!v) continue;
          if (v.length > 120) return badRequest(`Filter ${k} is too long`);
          q.set(k, v);
        }
        return dvEngine(`/v1/logs?${q.toString()}`);
      },
    },
  },
});
