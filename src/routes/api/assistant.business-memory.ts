import { createFileRoute } from "@tanstack/react-router";
import { forward, jsonBody } from "@/lib/assistant/memory-routes";

// AI assistant: business memory (company rules and terms the assistant follows). Everyone reads; the backend lets
// only the admin login add or change it.
export const Route = createFileRoute("/api/assistant/business-memory")({
  server: {
    handlers: {
      GET: async ({ request }) => forward(request, "GET", "/business-memory"),
      POST: async ({ request }) => {
        const b = ((await jsonBody(request)) ?? {}) as { title?: unknown; content?: unknown };
        return forward(request, "POST", "/business-memory", {
          title: String(b.title ?? "").slice(0, 200),
          content: String(b.content ?? "").slice(0, 4000),
        });
      },
    },
  },
});
