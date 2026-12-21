import { createFileRoute } from "@tanstack/react-router";
import { salesAction, salesView } from "@/lib/sales-proxy";

// The Sales orders page: views of the RGF Sales Module and the two AR actions (release, re-check balance) through
// the backend. See lib/sales-proxy.ts.
export const Route = createFileRoute("/api/sales")({
  server: {
    handlers: {
      GET: ({ request }) => {
        const url = new URL(request.url);
        return salesView(url.searchParams.get("view") ?? "status", url.searchParams);
      },
      POST: async ({ request }) => salesAction(await request.json().catch(() => ({}))),
    },
  },
});
