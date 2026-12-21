import { createFileRoute } from "@tanstack/react-router";
import { salesDecision, salesView } from "@/lib/sales-proxy";

// Sales orders: held orders the Sales Platform sent by webhook, and the AR team's decisions on them, through the
// backend. See lib/sales-proxy.ts.
export const Route = createFileRoute("/api/sales")({
  server: {
    handlers: {
      GET: ({ request }) => {
        const url = new URL(request.url);
        return salesView(url.searchParams.get("view") ?? "status", url.searchParams);
      },
      POST: async ({ request }) => salesDecision(await request.json().catch(() => ({}))),
    },
  },
});
