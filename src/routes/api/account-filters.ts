// Channel / Sub Channel / Customer Status / Account Level filters, from the CRM account fields held by the backend.
// Read-only: nothing here calls Zoho or sends a message. Behind the switch "wave2.zoho_sync": on n8n the filter bar is hidden.
import { createFileRoute } from "@tanstack/react-router";
import { coreFetch, switchMode } from "@/lib/core-client";

const SWITCH = "wave2.zoho_sync";
const json = (body: unknown, status = 200) =>
  new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json", "Cache-Control": "no-store" },
  });

export const Route = createFileRoute("/api/account-filters")({
  server: {
    handlers: {
      /** The clients the screen shows, and the filters: the client_ids that pass (matched by company name). */
      POST: async ({ request }) => {
        const mode = await switchMode(SWITCH);
        if (mode === "n8n") return json({ mode });
        try {
          const b = (await request.json()) as Record<string, unknown>;
          const list = (v: unknown) => (typeof v === "string" && v ? [v.slice(0, 200)] : []);
          const clients = (Array.isArray(b["clients"]) ? b["clients"] : [])
            .slice(0, 10000)
            .map((c) => {
              const o = (c ?? {}) as Record<string, unknown>;
              return {
                client_id: String(o["client_id"] ?? "").slice(0, 250),
                client_name: String(o["client_name"] ?? "").slice(0, 300),
                parent_name: String(o["parent_name"] ?? "").slice(0, 300),
              };
            });
          const res = await coreFetch("/v1/accounts/match", {
            method: "POST",
            actor: "dashboard",
            timeoutMs: 15_000,
            body: {
              clients,
              channel: list(b["channel"]),
              sub_channel: list(b["sub_channel"]),
              status: list(b["status"]),
              level: list(b["level"]),
            },
          });
          if (!res.ok) throw new Error(`backend ${res.status}`);
          return json({ mode, ...((await res.json()) as object) });
        } catch (err) {
          console.warn("[account-filters] match failed:", String(err).slice(0, 120));
          return json({ mode: "n8n" });
        }
      },
      /** No query: the dropdown values. With channel / sub_channel / status / level: the client_ids that pass. */
      GET: async ({ request }) => {
        const mode = await switchMode(SWITCH);
        if (mode === "n8n") return json({ mode });
        try {
          const params = new URL(request.url).searchParams;
          const wanted = ["channel", "sub_channel", "status", "level"].filter((k) => params.get(k));
          const path =
            wanted.length === 0 && !params.has("ids")
              ? "/v1/accounts/options"
              : `/v1/accounts/filter?${wanted
                  .map((k) => `${k}=${encodeURIComponent(params.get(k) ?? "")}`)
                  .join("&")}`;
          const res = await coreFetch(path, {
            method: "GET",
            actor: "dashboard",
            timeoutMs: 8_000,
          });
          if (!res.ok) throw new Error(`backend ${res.status}`);
          return json({ mode, ...((await res.json()) as object) });
        } catch (err) {
          console.warn(
            "[account-filters] backend unreadable, hiding the filters:",
            String(err).slice(0, 120),
          );
          return json({ mode: "n8n" });
        }
      },
    },
  },
});
