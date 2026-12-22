import { createFileRoute } from "@tanstack/react-router";
import { badRequest, CONVERSATION_ID, forward, jsonBody } from "@/lib/assistant/memory-routes";

// AI assistant: one conversation of this login (load, create, rename / archive / restore, delete).
const path = (id: string) => `/conversations/${id}`;

export const Route = createFileRoute("/api/assistant/conversations/$id")({
  server: {
    handlers: {
      GET: async ({ request, params }) =>
        CONVERSATION_ID.test(params.id)
          ? forward(request, "GET", path(params.id))
          : badRequest("Conversation not found", 404),
      PUT: async ({ request, params }) =>
        CONVERSATION_ID.test(params.id)
          ? forward(request, "PUT", path(params.id), (await jsonBody(request)) ?? {})
          : badRequest("Conversation not found", 404),
      PATCH: async ({ request, params }) => {
        if (!CONVERSATION_ID.test(params.id)) return badRequest("Conversation not found", 404);
        const b = ((await jsonBody(request)) ?? {}) as { title?: unknown; status?: unknown };
        const patch: Record<string, string> = {};
        if (typeof b.title === "string") patch["title"] = b.title.slice(0, 200);
        if (b.status === "active" || b.status === "archived") patch["status"] = b.status;
        return forward(request, "PATCH", path(params.id), patch);
      },
      DELETE: async ({ request, params }) =>
        CONVERSATION_ID.test(params.id)
          ? forward(request, "DELETE", path(params.id))
          : badRequest("Conversation not found", 404),
    },
  },
});
