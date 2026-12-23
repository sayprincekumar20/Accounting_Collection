import { createFileRoute } from "@tanstack/react-router";
import { saveBill } from "@/lib/purchases-proxy";

// Save a draft bill (New Bill, Edit Bill). Named employees only; see saveBill in lib/purchases-proxy.ts.
export const Route = createFileRoute("/api/purchases/bills")({
  server: {
    handlers: {
      POST: ({ request }) => saveBill(request),
    },
  },
});
