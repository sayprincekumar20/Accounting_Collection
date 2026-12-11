import { escalationsFor, loadAuthorshipContext } from "@/lib/authorship";
import { createFileRoute } from "@tanstack/react-router";
import {
  vapiFetch,
  extractClientId,
  extractClientName,
  extractSummaryAndSatisfaction,
  parseTranscript,
  type VapiCall,
} from "@/lib/vapi-server";

// Direct Vapi API call — replaces the old N8N_WEBHOOK_BASE_URL proxy.
// Same response shape as before: a single CallDetail object.

export const Route = createFileRoute("/api/vapi-call-detail")({
  server: {
    handlers: {
      GET: async ({ request }) => {
        try {
          const url = new URL(request.url);
          const callId = url.searchParams.get("callId");
          if (!callId) {
            return new Response(JSON.stringify({ error: "callId is required" }), {
              status: 400,
              headers: { "Content-Type": "application/json" },
            });
          }

          const call = await vapiFetch<
            VapiCall & {
              id: string;
              startedAt?: string;
              createdAt?: string;
              endedAt?: string;
              customer?: { number?: string };
              status?: string;
              endedReason?: string;
              cost?: number;
              recordingUrl?: string;
              artifact?: { recordingUrl?: string } | null;
            }
          >(`/call/${encodeURIComponent(callId)}`);
          const { callSummary, satisfaction } = extractSummaryAndSatisfaction(call);

          const startedAt = call.startedAt || call.createdAt || "";
          const endedAt = call.endedAt || "";
          const durationSeconds =
            startedAt && endedAt
              ? Math.max(
                  0,
                  Math.round((new Date(endedAt).getTime() - new Date(startedAt).getTime()) / 1000),
                )
              : 0;

          const detail = {
            callId: call.id,
            clientName: extractClientName(call),
            phone: call.customer?.number || "",
            status: call.status || "",
            endedReason: call.endedReason || "",
            startedAt,
            durationSeconds,
            cost: call.cost ?? 0,
            // recordingUrl points at OUR proxy route, not Vapi's raw R2 URL —
            // vapi-call-audio.ts is what actually streams the bytes. Only set
            // it when Vapi actually reports a recording exists for this call
            // (call.recordingUrl or call.artifact.recordingUrl) — this was
            // previously hardcoded to always be truthy, so the player showed
            // up (and silently failed to load) even for calls with no
            // recording at all (e.g. never connected).
            recordingUrl:
              call.recordingUrl || call.artifact?.recordingUrl
                ? `/api/vapi-call-audio?callId=${encodeURIComponent(call.id)}`
                : null,
            callSummary,
            satisfaction,
            turns: parseTranscript(call),
          };

          // Grace's "notified AR team" events for this client during (or just after) this call.
          let escalations: { reason: string; recorded_at: string; channel: string }[] = [];
          try {
            const clientId = extractClientId(call);
            if (clientId) {
              const ctx = await loadAuthorshipContext();
              const from = new Date(startedAt || 0).getTime() - 60 * 1000;
              const to = (endedAt ? new Date(endedAt).getTime() : Date.now()) + 10 * 60 * 1000;
              escalations = escalationsFor(ctx, [clientId], "VOICE").filter((e) => {
                const t = new Date(e.recorded_at).getTime();
                return t >= from && t <= to;
              });
            }
          } catch (err) {
            console.warn(
              "[vapi-call-detail] escalations lookup failed:",
              String(err).slice(0, 200),
            );
          }
          return new Response(JSON.stringify({ ...detail, escalations }), {
            headers: { "Content-Type": "application/json", "Cache-Control": "no-store" },
          });
        } catch (err) {
          console.error("[vapi-call-detail] fetch error:", err);
          return new Response(JSON.stringify({ error: "Failed to fetch call detail" }), {
            status: 500,
            headers: { "Content-Type": "application/json" },
          });
        }
      },
    },
  },
});
