import { createFileRoute } from "@tanstack/react-router";
import { fetchAllDataTableRows } from "@/lib/tables";

// The escalations from the backend. The status (OPEN / IN_PROGRESS / DONE ...) must come along: the Email and
// Calls pages use it to stop showing a case AR resolved (Prince, 16 Dec 2026).

const ESCALATIONS_DATA_TABLE_ID = "ANfkZZDIrDuC4RjK";

interface EscalationTableRow {
  entry_id: string;
  client_id: string;
  client_name: string;
  channel: string;
  reason: string;
  timestamp: string;
  status?: string;
  resolved_by?: string;
  handled_at?: string;
}

export const Route = createFileRoute("/api/escalations")({
  server: {
    handlers: {
      GET: async () => {
        try {
          const rows = await fetchAllDataTableRows<EscalationTableRow>(ESCALATIONS_DATA_TABLE_ID);

          const escalations = rows.map((r) => ({
            entry_id: r.entry_id,
            client_id: r.client_id,
            client_name: r.client_name,
            channel: r.channel,
            reason: r.reason,
            recorded_at: r.timestamp,
            status: r.status ?? "",
            resolved_by: r.resolved_by ?? "",
            handled_at: r.handled_at ?? "",
            // Same "Ref" ID as the escalation's post in the Cliq Sales channel (empty for older rows).
            ref: (r as { ref?: string }).ref || "",
          }));

          return new Response(JSON.stringify({ escalations }), {
            headers: { "Content-Type": "application/json", "Cache-Control": "no-store" },
          });
        } catch (err) {
          console.error("[escalations] fetch error:", err);
          return new Response(JSON.stringify({ error: "Failed to fetch escalations" }), {
            status: 500,
            headers: { "Content-Type": "application/json" },
          });
        }
      },
    },
  },
});
