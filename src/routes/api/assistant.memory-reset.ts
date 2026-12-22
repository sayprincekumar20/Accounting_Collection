import { createFileRoute } from "@tanstack/react-router";
import { badRequest, CONVERSATION_ID, forward, jsonBody } from "@/lib/assistant/memory-routes";

// AI assistant: Reset conversation memory (summary and short-term context) of one conversation, or of every
// conversation of this login. Messages and business memory stay.
export const Route = createFileRoute("/api/assistant/memory-reset")({
  server: {
    handlers: {
      POST: async ({ request }) => {
        const b = ((await jsonBody(request)) ?? {}) as { conversation_id?: unknown };
        const id = typeof b.conversation_id === "string" ? b.conversation_id : "";
        if (id && !CONVERSATION_ID.test(id)) return badRequest("Conversation not found", 404);
        return forward(request, "POST", "/memory/reset", id ? { conversation_id: id } : {});
      },
    },
  },
});
