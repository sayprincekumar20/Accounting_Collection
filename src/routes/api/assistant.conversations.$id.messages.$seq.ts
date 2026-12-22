import { createFileRoute } from "@tanstack/react-router";
import { badRequest, CONVERSATION_ID, forward, jsonBody } from "@/lib/assistant/memory-routes";

// AI assistant: record what the user decided on a confirmation card (Confirm / Cancel) in the saved message.
export const Route = createFileRoute("/api/assistant/conversations/$id/messages/$seq")({
  server: {
    handlers: {
      PATCH: async ({ request, params }) => {
        const seq = Number(params.seq);
        if (!CONVERSATION_ID.test(params.id) || !Number.isInteger(seq) || seq < 1)
          return badRequest("Message not found", 404);
        const b = ((await jsonBody(request)) ?? {}) as { confirm_state?: unknown };
        if (!["pending", "done", "cancelled"].includes(String(b.confirm_state)))
          return badRequest("confirm_state must be pending, done or cancelled");
        return forward(request, "PATCH", `/conversations/${params.id}/messages/${seq}`, {
          confirm_state: b.confirm_state,
        });
      },
    },
  },
});
