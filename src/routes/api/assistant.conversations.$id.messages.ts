import { createFileRoute } from "@tanstack/react-router";
import { badRequest, CONVERSATION_ID, forward, jsonBody } from "@/lib/assistant/memory-routes";

// AI assistant: add messages that did not go through the chat (a contact list attached, its review) to a
// conversation, creating the conversation on its first message. Also used to move browser-only conversations in.
export const Route = createFileRoute("/api/assistant/conversations/$id/messages")({
  server: {
    handlers: {
      POST: async ({ request, params }) => {
        if (!CONVERSATION_ID.test(params.id)) return badRequest("Conversation not found", 404);
        const b = ((await jsonBody(request)) ?? {}) as { title?: unknown; messages?: unknown };
        const messages = (Array.isArray(b.messages) ? b.messages : [])
          .filter(
            (m): m is { role: string; content: string; meta?: unknown } =>
              !!m && (m.role === "user" || m.role === "assistant") && typeof m.content === "string",
          )
          .slice(0, 50)
          .map((m) => ({
            role: m.role,
            content: m.content.slice(0, 60000),
            meta: m.meta && typeof m.meta === "object" ? m.meta : {},
          }));
        if (!messages.length) return badRequest("No messages");
        const created = await forward(request, "PUT", `/conversations/${params.id}`, {
          ...(typeof b.title === "string" ? { title: b.title.slice(0, 200) } : {}),
        });
        if (!created.ok) return created;
        return forward(request, "POST", `/conversations/${params.id}/messages`, { messages });
      },
    },
  },
});
