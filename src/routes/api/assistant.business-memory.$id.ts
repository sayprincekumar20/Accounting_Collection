import { createFileRoute } from "@tanstack/react-router";
import { badRequest, forward, jsonBody } from "@/lib/assistant/memory-routes";

// AI assistant: change or delete one business memory entry (admin login only; the backend checks).
export const Route = createFileRoute("/api/assistant/business-memory/$id")({
  server: {
    handlers: {
      PATCH: async ({ request, params }) => {
        if (!/^\d{1,12}$/.test(params.id)) return badRequest("Not found", 404);
        const b = ((await jsonBody(request)) ?? {}) as { title?: unknown; content?: unknown };
        const patch: Record<string, string> = {};
        if (typeof b.title === "string") patch["title"] = b.title.slice(0, 200);
        if (typeof b.content === "string") patch["content"] = b.content.slice(0, 4000);
        return forward(request, "PATCH", `/business-memory/${params.id}`, patch);
      },
      DELETE: async ({ request, params }) =>
        /^\d{1,12}$/.test(params.id)
          ? forward(request, "DELETE", `/business-memory/${params.id}`)
          : badRequest("Not found", 404),
    },
  },
});
