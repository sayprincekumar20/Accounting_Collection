import { createFileRoute } from "@tanstack/react-router";
import { purchasesView } from "@/lib/purchases-proxy";

// Purchases (read only): the Finance Hub's copy of Zoho Books Purchases, from the private rgf-purchases service.
// See lib/purchases-proxy.ts.
export const Route = createFileRoute("/api/purchases")({
  server: {
    handlers: {
      GET: ({ request }) => purchasesView(new URL(request.url).searchParams),
    },
  },
});
