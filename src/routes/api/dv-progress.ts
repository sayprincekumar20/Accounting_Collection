import { createFileRoute } from "@tanstack/react-router";
import { dvEngine } from "@/lib/dv-engine";

// Checks running now (and just finished), for the live progress bars on the Reviews list.
export const Route = createFileRoute("/api/dv-progress")({
  server: { handlers: { GET: async () => dvEngine("/v1/jobs/progress/live") } },
});
