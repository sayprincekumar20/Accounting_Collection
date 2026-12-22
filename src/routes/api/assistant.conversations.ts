import { createFileRoute } from "@tanstack/react-router";
import { badRequest, forward } from "@/lib/assistant/memory-routes";

// AI assistant: this login's conversations (list, search) and Clear all history (?confirm=true).
export const Route = createFileRoute("/api/assistant/conversations")({
  server: {
    handlers: {
      GET: async ({ request }) => {
        const u = new URL(request.url);
        const q = (u.searchParams.get("q") ?? "").trim();
        const status = u.searchParams.get("status") === "archived" ? "archived" : "active";
        if (q) {
          if (q.length < 2 || q.length > 120) return badRequest("Search for 2 to 120 characters");
          return forward(request, "GET", `/search?q=${encodeURIComponent(q)}&status=all`);
        }
        return forward(request, "GET", `/conversations?status=${status}`);
      },
      DELETE: async ({ request }) => {
        if (new URL(request.url).searchParams.get("confirm") !== "true")
          return badRequest("Add confirm=true to delete every conversation");
        return forward(request, "DELETE", "/conversations?confirm=true");
      },
    },
  },
});
