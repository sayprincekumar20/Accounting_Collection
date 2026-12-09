import { createFileRoute } from "@tanstack/react-router";
import { engineAction, engineView } from "@/lib/engine-proxy";

// The Engine page's data and its few actions (kill switch, dismiss an alert, Call again). See lib/engine-proxy.ts.
export const Route = createFileRoute("/api/engine")({
  server: {
    handlers: {
      GET: ({ request }) => {
        const url = new URL(request.url);
        return engineView(url.searchParams.get("view") ?? "status", url.searchParams);
      },
      POST: async ({ request }) => engineAction(await request.json().catch(() => ({}))),
    },
  },
});
