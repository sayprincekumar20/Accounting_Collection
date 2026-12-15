import { createFileRoute } from "@tanstack/react-router";
import { salesView } from "@/lib/sales-proxy";

// The Sales Orders page's data: read-only views of the RGF Sales Module through the backend. See lib/sales-proxy.ts.
export const Route = createFileRoute("/api/sales")({
  server: {
    handlers: {
      GET: ({ request }) => {
        const url = new URL(request.url);
        return salesView(url.searchParams.get("view") ?? "status", url.searchParams);
      },
    },
  },
});
