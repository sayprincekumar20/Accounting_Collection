import { createFileRoute } from "@tanstack/react-router";
import { forwardWebhook } from "@/lib/webhook-forward";

// PUBLIC (no dashboard login, see auth-gate): provider webhooks passed on to the private backend.
const handle = ({ request }: { request: Request }) => forwardWebhook(request);

export const Route = createFileRoute("/v1/webhooks/$")({
  server: { handlers: { POST: handle, GET: handle } },
});
