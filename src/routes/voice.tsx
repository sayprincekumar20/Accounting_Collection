import { isActiveEscalation, isOpenPromiseOrHold } from "@/lib/promise-state";
import { readOrThrow } from "@/lib/api-error";
import { nextAttemptLabel } from "@/lib/retry-schedule";
import { CallAgainButton } from "@/components/collections/CallAgainButton";
import { createFileRoute } from "@tanstack/react-router";
import { CallBacks } from "@/components/collections/CallBacks";
import { useQuery } from "@tanstack/react-query";
import { useEffect, useState } from "react";
import { PhoneIncoming, PhoneOutgoing, Globe, X } from "lucide-react";
import { AppShell } from "@/components/AppShell";
import { StatCard, ChannelBadge, RefreshButton } from "@/components/collections/Bits";
import {
  SummaryCell,
  PromiseCell,
  EscalatedCell,
  NotReachedCell,
  RefTag,
} from "@/components/collections/LogCells";
import { isNotReachedReason } from "@/lib/escalation-alerts";
import { promiseForCall } from "@/lib/overview-calc";
import { Pager } from "@/components/collections/Pager";
import { usePaged } from "@/lib/use-paged";
import { LogFilterBar } from "@/components/collections/LogFilters";
import {
  matchesLogFilters,
  sourceLabel,
  useLogFilters,
  type FilterableRow,
} from "@/lib/log-filters";

export const Route = createFileRoute("/voice")({
  head: () => ({
    meta: [
      { title: "Voice Call Logs | Rare Global Food Finance Hub" },
      {
        name: "description",
        content:
          "AI voice call logs — call ID, assistant, customer number, ended reason, recording and full transcript, synced live from Vapi.",
      },
      { property: "og:title", content: "Voice Call Logs | Rare Global Food Finance Hub" },
    ],
  }),
  component: VoiceLogs,
});

interface CallListItem {
  call_id: string;
  client_id: string;
  client_name: string;
  phone: string;
  status: string;
  endedReason: string;
  startedAt: string;
  cost: number;
  hasContent: boolean;
  preview: string;
  callSummary?: string;
  satisfactionOverall?: number | null;
  type?: string;
  endedAt?: string;
  assistantName?: string;
  phoneNumberName?: string;
  triggerSource?: string;
  requestedBy?: string;
}

interface CallTurn {
  role: "assistant" | "client";
  text: string;
}

interface CallSatisfaction {
  clarity: number | null;
  tone: number | null;
  resolution: number | null;
  overall: number | null;
}

interface CallDetail {
  escalations?: { reason: string; recorded_at: string; channel: string; ref?: string }[];
  callId: string;
  clientName: string;
  phone: string;
  status: string;
  endedReason: string;
  startedAt: string;
  durationSeconds: number;
  cost: number;
  recordingUrl: string | null;
  callSummary?: string;
  satisfaction?: CallSatisfaction | null;
  turns: CallTurn[];
}

interface PromiseRow {
  client_id: string;
  channel: string;
  promise_date: string;
  reason: string;
  recorded_at: string;
}

interface EscalationRow {
  client_id: string;
  channel: string;
  reason: string;
  recorded_at: string;
}

function reasonLabel(reason: string) {
  const map: Record<string, string> = {
    payment_promise: "Promise to Pay",
    investigation_hold: "Investigation Hold",
    client_unavailable: "Client Unavailable",
    business_closed_pending_review: "Business Closed (Pending Review)",
  };
  return map[reason] ?? reason;
}

function formatDuration(seconds: number | null | undefined): string {
  if (!seconds) return "—";
  const m = Math.floor(seconds / 60);
  const s = Math.round(seconds % 60);
  return `${m}m ${s.toString().padStart(2, "0")}s`;
}

function shortId(id: string | null) {
  if (!id) return "—";
  return `${id.slice(0, 4)}…${id.slice(-4)}`;
}

// Vapi's own endedReason taxonomy (https://docs.vapi.ai/calls/call-ended-reason) -
// `status` is almost always just "ended" once a call finishes, so it can't tell you
// whether the customer actually answered. endedReason is the real signal.
const ENDED_REASON_LABELS: Record<string, string> = {
  "assistant-ended-call": "Ended by Assistant",
  "assistant-ended-call-after-message-spoken": "Ended by Assistant",
  "assistant-ended-call-with-hangup-task": "Ended by Assistant",
  "assistant-said-end-call-phrase": "Ended by Assistant",
  "assistant-forwarded-call": "Transferred",
  "assistant-join-timed-out": "Assistant Failed to Join",
  "customer-ended-call": "Customer Ended Call",
  "customer-busy": "Line Busy",
  "customer-did-not-answer": "No Answer",
  "customer-did-not-give-microphone-permission": "Mic Permission Denied",
  "customer-ended-call-before-warm-transfer": "Hung Up Before Transfer",
  "customer-ended-call-after-warm-transfer-attempt": "Hung Up After Transfer Attempt",
  "customer-ended-call-during-transfer": "Hung Up During Transfer",
  "exceeded-max-duration": "Max Duration Reached",
  "silence-timed-out": "No Response (Silence)",
  voicemail: "Reached Voicemail",
  "manually-canceled": "Manually Canceled",
  "worker-shutdown": "System Restarted (Retry)",
  "call-deleted": "Deleted",
  "scheduled-call-deleted": "Scheduled Call Canceled",
  "assistant-not-found": "Assistant Not Found",
  "assistant-not-valid": "Assistant Misconfigured",
  "assistant-request-failed": "Assistant Setup Failed",
  "phone-call-provider-closed-websocket": "Call Dropped (Connection Lost)",
  "twilio-failed-to-connect-call": "Failed to Connect",
  "twilio-reported-customer-misdialed": "Invalid Number",
  "vonage-failed-to-connect-call": "Failed to Connect",
  "vonage-rejected": "Call Rejected",
  "vonage-disconnected": "Disconnected",
};

const NOT_ANSWERED_REASONS = new Set([
  "customer-did-not-answer",
  "customer-busy",
  "voicemail",
  "customer-did-not-give-microphone-permission",
]);

const FAILED_REASONS = new Set([
  "assistant-not-found",
  "assistant-not-valid",
  "assistant-request-failed",
  "assistant-join-timed-out",
  "phone-call-provider-closed-websocket",
  "twilio-failed-to-connect-call",
  "twilio-reported-customer-misdialed",
  "vonage-failed-to-connect-call",
  "vonage-rejected",
  "vonage-disconnected",
  "worker-shutdown",
  "manually-canceled",
  "call-deleted",
  "scheduled-call-deleted",
]);

/** The real connection outcome for this call, based on Vapi's endedReason - not status. */
function callOutcome(endedReason: string, status: string): "connected" | "not_answered" | "failed" {
  const r = endedReason || "";
  if (NOT_ANSWERED_REASONS.has(r)) return "not_answered";
  if (FAILED_REASONS.has(r)) return "failed";
  if (r.includes("error") || r.startsWith("call.")) return "failed";
  if (!r) return status === "ended" || status === "completed" ? "connected" : "failed";
  return "connected";
}

function endedReasonLabel(raw: string, status: string): string {
  if (!raw)
    return status === "ended" || status === "completed" ? "Call Ended" : status || "Unknown";
  return (
    ENDED_REASON_LABELS[raw] ??
    raw
      .replace(/^call\.[a-z.-]+\./, "")
      .replace(/-/g, " ")
      .replace(/\b\w/g, (c) => c.toUpperCase())
  );
}

function outcomeTone(outcome: "connected" | "not_answered" | "failed") {
  if (outcome === "connected") return "bg-success/12 text-success border-success/30";
  if (outcome === "not_answered") return "bg-warning/18 text-warning border-warning/40";
  return "bg-destructive/12 text-destructive border-destructive/30";
}

function formatClientTime(iso: string) {
  try {
    return new Date(iso).toLocaleString("en-PH", {
      month: "short",
      day: "numeric",
      hour: "2-digit",
      minute: "2-digit",
    });
  } catch {
    return iso;
  }
}

function useCallsList() {
  return useQuery({
    queryKey: ["vapi-calls-list"],
    queryFn: async () => {
      const d = await readOrThrow<{ calls?: CallListItem[] }>(
        await fetch("/api/vapi-calls-list"),
        "Voice calls fetch failed",
      );
      return d.calls ?? [];
    },
    refetchInterval: 14400000, // 4 hours -- see hard-refresh button for on-demand updates
  });
}

function useCallDetail(callId: string | null) {
  return useQuery({
    queryKey: ["vapi-call-detail", callId],
    queryFn: async () => {
      const r = await fetch(`/api/vapi-call-detail?callId=${encodeURIComponent(callId!)}`);
      if (!r.ok) throw new Error("Call detail fetch failed");
      return (await r.json()) as CallDetail;
    },
    enabled: !!callId,
  });
}

interface ClientRow {
  client_id: string;
  client_name: string;
  parent_name: string;
  contact_person: string;
  email: string;
  phone: string;
  next_retry_at?: string;
  retry_reason?: string;
}

function satisfactionTone(score: number | null | undefined) {
  if (score == null) return "bg-muted text-muted-foreground";
  if (score >= 8) return "bg-success/12 text-success";
  if (score >= 5) return "bg-warning/18 text-warning";
  return "bg-destructive/12 text-destructive";
}

function useClientsList() {
  return useQuery({
    queryKey: ["clients-list"],
    queryFn: async () => {
      const r = await fetch("/api/clients-list");
      if (!r.ok) throw new Error("Clients fetch failed");
      const d = await r.json();
      return (d.clients ?? []) as ClientRow[];
    },
    refetchInterval: 14400000, // 4 hours -- see hard-refresh button for on-demand updates
  });
}

function usePromisesAndEscalations() {
  return useQuery({
    queryKey: ["voice-promises-escalations"],
    queryFn: async () => {
      const [pRes, eRes] = await Promise.all([
        fetch("/api/promise-history").then((r) => r.json()),
        fetch("/api/escalations").then((r) => r.json()),
      ]);
      return {
        promises: ((pRes.promises ?? []) as PromiseRow[]).filter(isOpenPromiseOrHold),
        escalations: ((eRes.escalations ?? []) as EscalationRow[]).filter((e) =>
          isActiveEscalation(e as { status?: string }),
        ),
      };
    },
    refetchInterval: 14400000, // 4 hours -- see hard-refresh button for on-demand updates
  });
}

/** Most recent promise/escalation for this client on the voice channel, if any. */
function latestFor<T extends { client_id: string; channel: string; recorded_at: string }>(
  rows: T[],
  clientId: string,
): T | undefined {
  return rows
    .filter((r) => r.client_id === clientId && String(r.channel).toLowerCase() === "voice")
    .sort((a, b) => new Date(b.recorded_at).getTime() - new Date(a.recorded_at).getTime())[0];
}

function VoiceLogs() {
  const { data: callsData, isLoading, isFetching, error, refetch } = useCallsList();
  const calls = callsData ?? [];
  const { data: flags } = usePromisesAndEscalations();
  const promises = flags?.promises ?? [];
  // Escalations are raised by the client. "Not reached by phone" (call + retry unanswered) is its own status.
  const allEscalations = flags?.escalations ?? [];
  const escalations = allEscalations.filter((e) => !isNotReachedReason(e.reason));
  const notReachedRows = allEscalations.filter((e) => isNotReachedReason(e.reason));
  const { data: clientsData } = useClientsList();
  const clients = clientsData ?? [];

  const [active, setActive] = useState<string | null>(null);
  const [audioFailed, setAudioFailed] = useState(false);
  const activeItem = calls.find((c) => c.call_id === active) ?? null;
  const activeClient = activeItem
    ? clients.find((cl) => cl.client_id === activeItem.client_id)
    : undefined;
  const { data: detail } = useCallDetail(activeItem?.call_id ?? null);

  useEffect(() => {
    setAudioFailed(false);
  }, [activeItem?.call_id]);

  useEffect(() => {
    if (!activeItem) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") setActive(null);
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [activeItem]);

  const connected = calls.filter(
    (c) => callOutcome(c.endedReason, c.status) === "connected",
  ).length;
  const notConnected = calls.length - connected;

  // Same filter bar as the text channels; status means call outcome here.
  const [filters, setFilters, clearFilters] = useLogFilters("voice");
  const rowFor = (c: CallListItem): FilterableRow => {
    const client = clients.find((cl) => cl.client_id === c.client_id);
    return {
      name: client?.parent_name || client?.client_name || c.client_name || "",
      contact: client?.contact_person,
      extra: `${c.phone || ""} ${c.call_id}`,
      reached: callOutcome(c.endedReason, c.status) === "connected",
      hasPromise: !!promiseForCall(promises, c),
      hasEscalation: !!latestFor(escalations, c.client_id),
      lastActivity: c.endedAt || c.startedAt,
      source: c.triggerSource,
    };
  };
  const visible = calls.filter((c) => matchesLogFilters(rowFor(c), filters));
  const { paged, pager } = usePaged(visible, 50);
  // "Call again" is on every call row; the next attempt only on the LATEST call of each client.
  const latestCallId = new Map<string, string>();
  for (const c of calls
    .slice()
    .sort((a, b) => new Date(a.startedAt).getTime() - new Date(b.startedAt).getTime()))
    if (c.client_id) latestCallId.set(c.client_id, c.call_id);
  const toggleStatus = (st: "reached" | "not_reached" | "promised") =>
    setFilters({ status: filters.status === st ? "all" : st });

  return (
    <AppShell
      title="To do"
      subtitle="AI voice calls · Vapi · Accounting Assistant · live"
      actions={<RefreshButton isFetching={isFetching} onRefresh={() => refetch()} />}
    >
      <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
        <StatCard label="Total calls" value={String(calls.length)} tone="primary" />
        <StatCard
          label="Connected"
          value={String(connected)}
          onClick={() => toggleStatus("reached")}
          active={filters.status === "reached"}
        />
        <StatCard
          label="Not answered / failed"
          value={String(notConnected)}
          onClick={() => toggleStatus("not_reached")}
          active={filters.status === "not_reached"}
        />
        <StatCard
          label="Promises to pay"
          value={String(calls.filter((c) => promiseForCall(promises, c)).length)}
          hint="Confirmed on a call"
          onClick={() => toggleStatus("promised")}
          active={filters.status === "promised"}
        />
      </div>

      <CallBacks />

      <div className="mt-5">
        <LogFilterBar
          variant="voice"
          filters={filters}
          onChange={setFilters}
          onClear={clearFilters}
          shown={visible.length}
          total={calls.length}
        />
      </div>

      <section className="surface-card mt-5 overflow-hidden">
        <header className="flex flex-wrap items-center justify-between gap-2 border-b border-border px-4 py-3">
          <h2 className="text-sm font-bold uppercase tracking-[0.1em]">Calls</h2>
          <span className="text-xs text-muted-foreground">
            {visible.length === calls.length
              ? `${calls.length} logged`
              : `${visible.length} of ${calls.length} shown`}
          </span>
        </header>
        <div className="overflow-x-auto">
          <table className="w-full min-w-[1280px] text-sm">
            <thead>
              <tr className="border-b border-border text-left text-[11px] uppercase tracking-[0.12em] text-muted-foreground">
                <th className="px-4 py-2.5 font-semibold">Client name</th>
                <th className="px-4 py-2.5 font-semibold">Contact person</th>
                <th className="px-4 py-2.5 font-semibold">Ended reason</th>
                <th className="px-4 py-2.5 font-semibold">Summary</th>
                <th className="px-4 py-2.5 font-semibold">Promise date</th>
                <th className="px-4 py-2.5 font-semibold">Escalated</th>
                <th className="px-4 py-2.5 font-semibold">Start time</th>
                <th className="px-4 py-2.5 font-semibold">Call ID</th>
                <th className="px-4 py-2.5 font-semibold">Assistant</th>
                <th className="px-4 py-2.5 font-semibold">Last activity</th>
                <th className="px-4 py-2.5 font-semibold">Type</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-border">
              {paged.map((c) => {
                const promise = latestFor(promises, c.client_id);
                const escalation = latestFor(escalations, c.client_id);
                const notReached = escalation ? undefined : latestFor(notReachedRows, c.client_id);
                const client = clients.find((cl) => cl.client_id === c.client_id);
                const type = callType(c.type);
                return (
                  <tr
                    key={c.call_id}
                    onClick={() => setActive(c.call_id)}
                    className={`cursor-pointer transition-colors ${
                      c.call_id === active ? "bg-secondary" : "hover:bg-muted"
                    }`}
                  >
                    <td className="px-4 py-3">
                      <span className="block truncate font-medium">
                        {client?.parent_name || client?.client_name || c.client_name || "—"}
                      </span>
                    </td>
                    <td className="px-4 py-3">
                      <span className="block truncate font-medium">
                        {client?.contact_person || "—"}
                      </span>
                      <span className="block text-[11px] text-muted-foreground">
                        {c.phone || client?.phone || "—"}
                      </span>
                    </td>
                    <td className="px-4 py-3">
                      <span
                        title={c.endedReason}
                        className={`inline-flex rounded-full border px-2.5 py-0.5 text-[11px] font-semibold ${outcomeTone(callOutcome(c.endedReason, c.status))}`}
                      >
                        {endedReasonLabel(c.endedReason, c.status)}
                      </span>
                      <span className="mt-1 block space-y-1">
                        {latestCallId.get(c.client_id) === c.call_id && client?.next_retry_at ? (
                          <span className="block text-[11px] font-semibold text-warning">
                            Next attempt {nextAttemptLabel(client.next_retry_at)}
                          </span>
                        ) : null}
                        {c.client_id ? (
                          <CallAgainButton
                            clientId={c.client_id}
                            clientName={client?.client_name || c.client_name}
                            compact
                          />
                        ) : null}
                      </span>
                    </td>
                    <td className="px-4 py-3">
                      <SummaryCell ourText={c.callSummary || c.preview} />
                      {c.satisfactionOverall != null ? (
                        <span
                          className={`mt-1 inline-flex rounded-full px-2 py-0.5 text-[10px] font-semibold ${satisfactionTone(c.satisfactionOverall)}`}
                        >
                          {c.satisfactionOverall}/10 satisfaction
                        </span>
                      ) : null}
                    </td>
                    <td className="px-4 py-3">
                      <PromiseCell promise={promise} />
                    </td>
                    <td className="px-4 py-3">
                      {escalation || !notReached ? (
                        <EscalatedCell escalation={escalation} />
                      ) : (
                        <NotReachedCell row={notReached} />
                      )}
                    </td>
                    <td className="px-4 py-3 whitespace-nowrap text-muted-foreground">
                      {formatClientTime(c.startedAt)}
                    </td>
                    <td
                      className="px-4 py-3 font-mono text-xs text-muted-foreground"
                      title={c.call_id}
                    >
                      {shortId(c.call_id)}
                    </td>
                    <td className="px-4 py-3">
                      <span className="block font-semibold">
                        {(c.assistantName || "Grace").trim()}
                      </span>
                      {c.phoneNumberName ? (
                        <span className="block text-[11px] text-muted-foreground">
                          {c.phoneNumberName}
                        </span>
                      ) : null}
                    </td>
                    <td className="px-4 py-3 whitespace-nowrap text-muted-foreground">
                      {c.endedAt ? formatClientTime(c.endedAt) : "—"}
                    </td>
                    <td className="px-4 py-3">
                      <span className="inline-flex items-center gap-1.5 rounded-full bg-muted px-2.5 py-0.5 text-[11px] font-semibold">
                        {type === "Inbound" ? (
                          <PhoneIncoming className="h-3 w-3" />
                        ) : type === "Web" ? (
                          <Globe className="h-3 w-3" />
                        ) : (
                          <PhoneOutgoing className="h-3 w-3" />
                        )}
                        {type}
                      </span>
                      {c.triggerSource ? (
                        <span className="mt-1 block text-[11px] font-semibold text-foreground">
                          {sourceLabel(c.triggerSource, c.requestedBy)}
                        </span>
                      ) : null}
                    </td>
                  </tr>
                );
              })}
              {isLoading ? (
                <tr>
                  <td colSpan={11} className="px-4 py-8 text-center text-sm text-muted-foreground">
                    Loading calls from Vapi…
                  </td>
                </tr>
              ) : null}
              {error ? (
                <tr>
                  <td colSpan={11} className="px-4 py-8 text-center text-sm text-destructive">
                    Could not load calls from Vapi.
                    {error instanceof Error && error.message ? ` ${error.message}` : ""}
                  </td>
                </tr>
              ) : null}
              {!isLoading && !error && calls.length === 0 ? (
                <tr>
                  <td colSpan={11} className="px-4 py-8 text-center text-sm text-muted-foreground">
                    No voice calls logged yet.
                  </td>
                </tr>
              ) : null}
            </tbody>
          </table>
        </div>
        <Pager {...pager} />
      </section>

      {activeItem ? (
        <>
          <div
            onClick={() => setActive(null)}
            className="fixed inset-0 z-40 bg-foreground/40 backdrop-blur-[2px] animate-in fade-in"
          />
          <aside
            role="dialog"
            aria-label="Call detail"
            className="fixed inset-y-0 right-0 z-50 flex w-full max-w-xl flex-col overflow-y-auto border-l border-border bg-card shadow-2xl animate-in slide-in-from-right duration-200"
          >
            <header className="sticky top-0 z-10 flex flex-wrap items-start justify-between gap-3 border-b border-border bg-card px-5 py-4">
              <div>
                <h2 className="text-base font-bold">
                  {formatClientTime(activeItem.startedAt)} · outboundPhoneCall
                </h2>
                <dl className="mt-2 space-y-1 text-xs text-muted-foreground">
                  <div>
                    <span className="font-semibold text-foreground">Call ID:</span>{" "}
                    <span className="font-mono">{activeItem.call_id}</span>
                  </div>
                  <div>
                    <span className="font-semibold text-foreground">Assistant:</span> Accounting
                    Assistant
                  </div>
                  <div>
                    <span className="font-semibold text-foreground">Client name:</span>{" "}
                    {activeClient?.parent_name ||
                      activeClient?.client_name ||
                      activeItem.client_name}
                  </div>
                  <div>
                    <span className="font-semibold text-foreground">Contact person:</span>{" "}
                    {activeClient?.contact_person || "—"} ·{" "}
                    {activeItem.phone || activeClient?.phone || "—"}
                  </div>
                  <div>
                    <span className="font-semibold text-foreground">Ended:</span>{" "}
                    {endedReasonLabel(activeItem.endedReason, activeItem.status)}
                  </div>
                </dl>
                <div className="mt-2 flex flex-wrap items-center gap-2">
                  <ChannelBadge channel="voice" />
                  <span
                    className={`inline-flex rounded-full border px-2.5 py-0.5 text-[11px] font-semibold ${outcomeTone(callOutcome(activeItem.endedReason, activeItem.status))}`}
                  >
                    {endedReasonLabel(activeItem.endedReason, activeItem.status)}
                  </span>
                  {detail ? (
                    <span className="rounded-full bg-muted px-3 py-1 text-xs font-semibold tabular-nums">
                      {formatDuration(detail.durationSeconds)}
                    </span>
                  ) : null}
                </div>
              </div>
              <button
                onClick={() => setActive(null)}
                aria-label="Close call detail"
                className="rounded-md p-1 text-muted-foreground hover:bg-muted"
              >
                <X className="h-4 w-4" />
              </button>
            </header>

            <div className="space-y-5 p-5">
              {(detail?.escalations ?? []).length ? (
                <section className="space-y-2">
                  {(detail?.escalations ?? []).map((e, i) => (
                    <div
                      key={i}
                      className="rounded-lg border border-destructive/30 bg-destructive/5 px-3 py-2"
                    >
                      <p className="text-[11px] font-bold uppercase tracking-[0.1em] text-destructive">
                        Grace notified the AR team · {formatClientTime(e.recorded_at)}
                      </p>
                      <p className="mt-0.5 text-sm">{e.reason}</p>
                      <RefTag refId={e.ref} className="mt-1" />
                    </div>
                  ))}
                </section>
              ) : null}
              {detail?.callSummary || detail?.satisfaction ? (
                <div>
                  <h3 className="mb-2 text-xs font-bold uppercase tracking-[0.12em] text-muted-foreground">
                    Call Summary
                  </h3>
                  {detail?.callSummary ? (
                    <p className="mb-3 text-sm">{detail.callSummary}</p>
                  ) : (
                    <p className="mb-3 text-xs text-muted-foreground">
                      Not available for this call (analysis wasn't enabled yet when it happened).
                    </p>
                  )}
                  {detail?.satisfaction ? (
                    <div className="grid grid-cols-2 gap-2 sm:grid-cols-4">
                      {(
                        [
                          { label: "Clarity", value: detail.satisfaction.clarity },
                          { label: "Tone", value: detail.satisfaction.tone },
                          { label: "Resolution", value: detail.satisfaction.resolution },
                          { label: "Overall", value: detail.satisfaction.overall },
                        ] as const
                      ).map((s) => (
                        <div
                          key={s.label}
                          className={`rounded-lg px-3 py-2 text-center ${satisfactionTone(s.value)}`}
                        >
                          <div className="text-lg font-black">{s.value ?? "—"}</div>
                          <div className="text-[10px] font-semibold uppercase tracking-wide">
                            {s.label}
                          </div>
                        </div>
                      ))}
                    </div>
                  ) : null}
                </div>
              ) : null}

              <div>
                <h3 className="mb-2 text-xs font-bold uppercase tracking-[0.12em] text-muted-foreground">
                  Recording
                </h3>
                {detail?.recordingUrl && !audioFailed ? (
                  <audio
                    controls
                    preload="none"
                    src={`/api/vapi-call-audio?callId=${encodeURIComponent(activeItem.call_id)}`}
                    className="w-full"
                    onError={() => setAudioFailed(true)}
                  />
                ) : (
                  <p className="rounded-lg border border-dashed border-border px-4 py-3 text-xs text-muted-foreground">
                    No recording available for this call.
                  </p>
                )}
              </div>

              <div>
                <h3 className="mb-3 text-xs font-bold uppercase tracking-[0.12em] text-muted-foreground">
                  Transcript
                </h3>
                {detail?.turns?.length ? (
                  <ol className="space-y-4">
                    {detail.turns.map((t, i) => (
                      <li
                        key={i}
                        className={`flex flex-col gap-1 ${t.role === "client" ? "items-end" : "items-start"}`}
                      >
                        <div className="text-[11px] text-muted-foreground">
                          {t.role === "client"
                            ? activeClient?.contact_person || activeItem.client_name
                            : "Accounting Assistant"}
                        </div>
                        <div
                          className={`max-w-[80%] rounded-xl border px-3.5 py-2.5 text-sm ${
                            t.role === "client"
                              ? "border-transparent bg-primary text-primary-foreground"
                              : "border-border bg-muted"
                          }`}
                        >
                          {t.text}
                        </div>
                      </li>
                    ))}
                  </ol>
                ) : (
                  <p className="text-sm text-muted-foreground">
                    {detail ? "No transcript — this call did not connect." : "Loading transcript…"}
                  </p>
                )}
              </div>
            </div>
          </aside>
        </>
      ) : null}
    </AppShell>
  );
}

function callType(t?: string) {
  const v = String(t || "").toLowerCase();
  if (v.includes("inbound")) return "Inbound";
  if (v.includes("web")) return "Web";
  return "Outbound";
}
