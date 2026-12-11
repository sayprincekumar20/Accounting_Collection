import { isActiveEscalation, isOpenPromiseOrHold } from "@/lib/promise-state";
import { readOrThrow } from "@/lib/api-error";
import { useOpenFromLink } from "@/components/collections/open-from-link";
import type React from "react";
import { createFileRoute } from "@tanstack/react-router";
import { useQuery } from "@tanstack/react-query";
import { useEffect, useMemo, useState } from "react";
import { X } from "lucide-react";
import { AppShell } from "@/components/AppShell";
import { StatCard, ChannelBadge, RefreshButton } from "@/components/collections/Bits";
import { DeliveryBadge } from "@/components/collections/DeliveryBadge";
import { isFailed } from "@/lib/delivery";
import {
  ConversationStatus,
  SummaryCell,
  PromiseCell,
  EscalatedCell,
  RefTag,
} from "@/components/collections/LogCells";
import { LogFilterBar } from "@/components/collections/LogFilters";
import {
  matchesLogFilters,
  sourceLabel,
  useLogFilters,
  type FilterableRow,
} from "@/lib/log-filters";
import { ReplyComposer } from "@/components/collections/ReplyComposer";
import { EscalationBadge, PromiseBadge } from "@/components/collections/ClientDetailDialogs";
import { DaySeparator, LatestButton } from "@/components/collections/ChatScroll";
import { useChatScroll, withDaySeparators } from "@/lib/chat-scroll";

export const Route = createFileRoute("/viber")({
  head: () => ({
    meta: [
      { title: "Viber Inbox | Rare Global Food Collections" },
      {
        name: "description",
        content:
          "Viber conversations with overdue clients (sender Rare Global Food), synced live from Telerivet.",
      },
      { property: "og:title", content: "Viber Inbox | Rare Global Food Collections" },
    ],
  }),
  component: SmsInbox,
});

interface SmsMessage {
  role: "ai" | "client";
  content: string;
  ts: string;
  status?: string;
  error?: string;
  notified_ar?: boolean;
  promise_recorded?: boolean;
  author?: string;
  media?: { url: string; type: string; filename: string }[];
}
interface SmsConversation {
  client_id: string;
  client_name: string;
  notified_ar: boolean;
  promise_recorded: boolean;
  messages: SmsMessage[];
  escalations?: { reason: string; recorded_at: string; channel: string; ref?: string }[];
  lastMessageAt: string;
  lastMessagePreview: string;
  failed_count?: number;
}
interface ClientRow {
  client_id: string;
  client_name: string;
  parent_name: string;
  contact_person: string;
  phone: string;
  email: string;
  collection_amount: number;
  due_date: string;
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

function shortId(id: string) {
  const clean = id.replace(/\D/g, "") || id;
  return clean.length > 8 ? `${clean.slice(0, 4)}…${clean.slice(-4)}` : clean;
}
function shortDate(v: string | null | undefined) {
  if (!v) return "—";
  try {
    return new Date(v).toLocaleDateString("en-PH", {
      month: "short",
      day: "numeric",
      year: "numeric",
    });
  } catch {
    return v;
  }
}
function formatTs(ts: string | null | undefined): string {
  if (!ts) return "";
  try {
    return new Date(ts).toLocaleString("en-PH", {
      month: "short",
      day: "numeric",
      hour: "2-digit",
      minute: "2-digit",
    });
  } catch {
    return ts;
  }
}
function digits(v: string | null | undefined) {
  return (v || "").replace(/\D/g, "");
}
function hasReplied(c: SmsConversation) {
  // The client has written at least once (does not flip back when the AI answers).
  return c.messages.some((m) => m.role === "client");
}
function phoneDigitsFromClientId(clientId: string) {
  const part = clientId.includes("___") ? clientId.split("___")[1] : clientId;
  return digits(part);
}
// Most client IDs end in an email (PARENT___email), so the phone can't be read from the ID.
// Use the client's phone on file (Clients list) and fall back to the ID only if there is none.
// Compare the last 10 digits so 63917..., 0917... and 917... are the same number.
function latestForPhone<T extends { client_id: string; channel: string; recorded_at: string }>(
  rows: T[],
  phoneDigits: string,
  channel: string,
  clients: { client_id: string; phone?: string | null }[] = [],
): T | undefined {
  const last10 = (d: string) => d.slice(-10);
  const target = last10(phoneDigits);
  if (!target) return undefined;
  const phoneById = new Map(clients.map((cl) => [cl.client_id, digits(cl.phone)]));
  return rows
    .filter(
      (r) =>
        last10(phoneById.get(r.client_id) || phoneDigitsFromClientId(r.client_id)) === target &&
        String(r.channel).toLowerCase() === channel.toLowerCase(),
    )
    .sort((a, b) => new Date(b.recorded_at).getTime() - new Date(a.recorded_at).getTime())[0];
}

function useSmsConversations() {
  return useQuery({
    queryKey: ["viber-conversations"],
    queryFn: async () => {
      const [smsRes, clientsRes, pRes, eRes, qRes] = await Promise.all([
        fetch("/api/viber-conversations").then((r) =>
          readOrThrow<{ conversations?: unknown[] }>(r, "Failed to fetch Viber conversations"),
        ),
        fetch("/api/clients-list").then((r) => r.json()),
        fetch("/api/promise-history").then((r) => r.json()),
        fetch("/api/escalations").then((r) => r.json()),
        fetch("/api/reminder-queue-list")
          .then((r) => r.json())
          .catch(() => ({ queue: [] })),
      ]);
      return {
        conversations: (smsRes.conversations ?? []) as SmsConversation[],
        clients: (clientsRes.clients ?? []) as ClientRow[],
        promises: ((pRes.promises ?? []) as PromiseRow[]).filter(isOpenPromiseOrHold),
        escalations: ((eRes.escalations ?? []) as EscalationRow[]).filter((e) =>
          isActiveEscalation(e as { status?: string }),
        ),
        queue: (qRes.queue ?? []) as {
          client_id: string;
          trigger_source?: string;
          requested_by?: string;
        }[],
      };
    },
    refetchInterval: 30000,
    refetchIntervalInBackground: false,
  });
}

function SmsInbox() {
  const { data, isLoading, isFetching, error, refetch } = useSmsConversations();
  const promises = data?.promises ?? [];
  const escalations = data?.escalations ?? [];
  const clients = data?.clients ?? [];
  const sourceByClient = new Map((data?.queue ?? []).map((q) => [q.client_id, q]));
  const [filters, setFilters, clearFilters] = useLogFilters("viber");
  // Conversations are keyed by phone: match clients on the last 10 digits (63917…, 0917…, 917…).
  const last10 = (v: string | null | undefined) => digits(v).slice(-10);
  const clientForPhone = (phone: string) =>
    clients.find((cl) => !!last10(cl.phone) && last10(cl.phone) === last10(phone));

  const [active, setActive] = useState<string | null>(null);

  const conversations = useMemo(
    () =>
      (data?.conversations ?? [])
        .slice()
        .sort((a, b) => new Date(b.lastMessageAt).getTime() - new Date(a.lastMessageAt).getTime()),
    [data],
  );

  // ?open=<phone> (from the Contact button on Clients): open that client's conversation.
  useOpenFromLink(!!data, (phone) => {
    const hit = conversations.find((c) => last10(c.client_id) === last10(phone));
    if (hit) setActive(hit.client_id);
  });
  const activeItem = conversations.find((c) => c.client_id === active) ?? null;
  // WhatsApp-style: open at the latest message, follow new ones, 'Latest' button when scrolled up.
  const chat = useChatScroll(active, activeItem ? activeItem.messages.length : 0);
  const activeClient = activeItem
    ? clients.find((cl) => digits(cl.phone) === digits(activeItem.client_id))
    : undefined;
  const activePromise = activeItem
    ? latestForPhone(promises, digits(activeItem.client_id), "viber", clients)
    : undefined;
  const activeEscalation = activeItem
    ? latestForPhone(escalations, digits(activeItem.client_id), "viber", clients)
    : undefined;

  useEffect(() => {
    if (!activeItem) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") setActive(null);
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [activeItem]);

  const replied = conversations.filter((c) => hasReplied(c)).length;
  const notReplied = conversations.length - replied;
  const promiseCount = conversations.filter((c) => c.promise_recorded).length;

  // Same filter rules on every channel tab (search, status, period, source).
  const rowFor = (c: (typeof conversations)[number]): FilterableRow => {
    const client = clientForPhone(c.client_id);
    const q = client ? sourceByClient.get(client.client_id) : undefined;
    const last = c.messages[c.messages.length - 1];
    return {
      name: client?.parent_name || client?.client_name || c.client_name || c.client_id,
      contact: client?.contact_person,
      extra: `${c.client_id} ${client?.email || ""}`,
      clientReplies: c.messages.filter((m) => m.role === "client").length,
      lastFrom: last ? (last.role === "client" ? "client" : "us") : "",
      hasPromise:
        !!latestForPhone(promises, digits(c.client_id), "viber", clients) || !!c.promise_recorded,
      hasEscalation: !!latestForPhone(escalations, digits(c.client_id), "viber", clients),
      lastActivity: c.lastMessageAt,
      source: q?.trigger_source,
    };
  };
  const failedConvos = conversations.filter((c) => (c.failed_count ?? 0) > 0).length;
  const visible =
    filters.status === "failed"
      ? conversations.filter(
          (c) =>
            (c.failed_count ?? 0) > 0 &&
            matchesLogFilters(rowFor(c), { ...filters, status: "all" }),
        )
      : conversations.filter((c) => matchesLogFilters(rowFor(c), filters));
  const toggleStatus = (st: "replied" | "no_reply" | "promised" | "failed") =>
    setFilters({ status: filters.status === st ? "all" : st });

  return (
    <AppShell
      title="Messages"
      subtitle="Viber conversations · sender Rare Global Food · Telerivet (SMS is used only when Viber fails)"
      actions={<RefreshButton isFetching={isFetching} onRefresh={() => refetch()} />}
    >
      <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-5">
        <StatCard label="Total conversations" value={String(conversations.length)} tone="primary" />
        <StatCard
          label="Failed sends"
          value={String(failedConvos)}
          hint="Conversations with a message that was not delivered"
          onClick={() => toggleStatus("failed")}
          active={filters.status === "failed"}
        />
        <StatCard
          label="Replied"
          value={String(replied)}
          hint="Client wrote at least once"
          onClick={() => toggleStatus("replied")}
          active={filters.status === "replied"}
        />
        <StatCard
          label="Not replied"
          value={String(notReplied)}
          onClick={() => toggleStatus("no_reply")}
          active={filters.status === "no_reply"}
        />
        <StatCard
          label="Promises to pay"
          value={String(promiseCount)}
          hint="Confirmed on Viber"
          onClick={() => toggleStatus("promised")}
          active={filters.status === "promised"}
        />
      </div>

      <div className="mt-5">
        <LogFilterBar
          filters={filters}
          onChange={setFilters}
          onClear={clearFilters}
          shown={visible.length}
          total={conversations.length}
        />
      </div>

      <section className="surface-card mt-5 overflow-hidden">
        <header className="flex flex-wrap items-center justify-between gap-2 border-b border-border px-4 py-3">
          <h2 className="text-sm font-bold uppercase tracking-[0.1em]">Conversations</h2>
          <span className="text-xs text-muted-foreground">
            {visible.length === conversations.length
              ? `${conversations.length} logged`
              : `${visible.length} of ${conversations.length} shown`}
          </span>
        </header>
        <div className="overflow-x-auto">
          <table className="w-full min-w-[920px] table-fixed text-sm">
            <thead>
              <tr className="border-b border-border text-left text-[11px] uppercase tracking-[0.12em] text-muted-foreground">
                <th className="px-4 py-2.5 font-semibold w-[17%]">Client name</th>
                <th className="px-4 py-2.5 font-semibold w-[15%]">Contact person</th>
                <th className="px-4 py-2.5 font-semibold w-[12%]">Status</th>
                <th className="px-4 py-2.5 font-semibold w-[21%]">Summary</th>
                <th className="px-4 py-2.5 font-semibold w-[9%]">Promise date</th>
                <th className="px-4 py-2.5 font-semibold w-[13%]">Escalated</th>
                <th className="px-4 py-2.5 font-semibold w-[10%]">Last activity</th>
                <th className="px-4 py-2.5 font-semibold w-[6%]">ID</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-border">
              {visible.map((c) => {
                const src = (() => {
                  const cl = clientForPhone(c.client_id);
                  return cl ? sourceByClient.get(cl.client_id) : undefined;
                })();
                const promise = latestForPhone(promises, digits(c.client_id), "viber", clients);
                const escalation = latestForPhone(
                  escalations,
                  digits(c.client_id),
                  "viber",
                  clients,
                );
                const client = clients.find((cl) => digits(cl.phone) === digits(c.client_id));
                return (
                  <tr
                    key={c.client_id}
                    onClick={() => setActive(c.client_id)}
                    className={`cursor-pointer transition-colors ${
                      c.client_id === active ? "bg-secondary" : "hover:bg-muted"
                    }`}
                  >
                    <td className="px-4 py-3">
                      <span className="block truncate font-medium">
                        {client?.parent_name || client?.client_name || c.client_name}
                      </span>
                    </td>
                    <td className="px-4 py-3">
                      <span className="block truncate font-medium">
                        {client?.contact_person || c.client_name}
                      </span>
                      <span className="block text-[11px] text-muted-foreground">{c.client_id}</span>
                      {client?.email ? (
                        <span className="block text-[11px] text-muted-foreground">
                          {client.email}
                        </span>
                      ) : null}
                    </td>
                    <td className="px-4 py-3">
                      <ConversationStatus
                        failedCount={c.failed_count ?? 0}
                        clientReplies={c.messages.filter((m) => m.role === "client").length}
                        lastFrom={
                          c.messages.length
                            ? c.messages[c.messages.length - 1]?.role === "client"
                              ? "client"
                              : "us"
                            : ""
                        }
                      />
                    </td>
                    <td className="px-4 py-3">
                      <SummaryCell
                        clientText={
                          [...c.messages].reverse().find((m) => m.role === "client")?.content
                        }
                        ourText={
                          [...c.messages].reverse().find((m) => m.role === "ai")?.content ??
                          c.lastMessagePreview
                        }
                      />
                    </td>
                    <td className="px-4 py-3">
                      <PromiseCell promise={promise} />
                    </td>
                    <td className="px-4 py-3">
                      <EscalatedCell escalation={escalation} />
                    </td>
                    <td className="px-4 py-3 whitespace-nowrap text-muted-foreground">
                      {formatTs(c.lastMessageAt)}
                      {client ? (
                        <span className="block text-[11px]">
                          {peso(client.collection_amount)} due {shortDate(client.due_date)}
                        </span>
                      ) : null}
                      {src?.trigger_source ? (
                        <span className="mt-0.5 block text-[11px] font-semibold text-foreground">
                          {sourceLabel(src.trigger_source, src.requested_by)}
                        </span>
                      ) : null}
                    </td>
                    <td className="px-4 py-3 font-mono text-xs text-muted-foreground">
                      {shortId(c.client_id)}
                    </td>
                  </tr>
                );
              })}
              {isLoading ? (
                <tr>
                  <td colSpan={8} className="px-4 py-8 text-center text-sm text-muted-foreground">
                    Loading Viber conversations…
                  </td>
                </tr>
              ) : null}
              {error ? (
                <tr>
                  <td colSpan={8} className="px-4 py-8 text-center text-sm text-destructive">
                    Could not load Viber conversations.
                    {error instanceof Error && error.message ? ` ${error.message}` : ""}
                  </td>
                </tr>
              ) : null}
              {!isLoading && !error && conversations.length === 0 ? (
                <tr>
                  <td colSpan={8} className="px-4 py-8 text-center text-sm text-muted-foreground">
                    No Viber activity yet. Viber reminders appear here after a /call.
                  </td>
                </tr>
              ) : null}
            </tbody>
          </table>
        </div>
      </section>

      {activeItem ? (
        <>
          <div
            onClick={() => setActive(null)}
            className="fixed inset-0 z-40 bg-foreground/40 backdrop-blur-[2px] animate-in fade-in"
          />
          <aside
            role="dialog"
            aria-label="Conversation detail"
            className="fixed inset-y-0 right-0 z-[60] flex w-full max-w-xl flex-col overflow-hidden border-l border-border bg-card shadow-2xl animate-in slide-in-from-right duration-200"
          >
            <header className="sticky top-0 z-10 flex flex-wrap items-start justify-between gap-3 border-b border-border bg-card px-5 py-4">
              <div>
                <h2 className="text-base font-bold">
                  {activeClient?.parent_name || activeClient?.client_name || activeItem.client_name}
                </h2>
                <p className="mt-0.5 text-xs text-muted-foreground">
                  Contact: {activeClient?.contact_person || activeItem.client_name}
                </p>
                <dl className="mt-2 space-y-1 text-xs text-muted-foreground">
                  <div>
                    <span className="font-semibold text-foreground">Phone:</span>{" "}
                    {activeClient?.phone || activeItem.client_id}
                  </div>
                  {activeClient ? (
                    <div>
                      <span className="font-semibold text-foreground">Outstanding:</span>{" "}
                      {peso(activeClient.collection_amount)} · due{" "}
                      {shortDate(activeClient.due_date)}
                    </div>
                  ) : null}
                </dl>
                <div className="mt-2 flex flex-wrap items-center gap-2">
                  <ChannelBadge channel="viber" />
                  {activePromise ? (
                    <PromiseBadge
                      clientId={activeItem.client_id ?? ""}
                      clientName={activeItem.client_name ?? ""}
                      label={`Promised ${shortDate(activePromise.promise_date)} · ${reasonLabel(activePromise.reason)}`}
                    />
                  ) : (
                    <span className="rounded-full bg-muted px-2.5 py-0.5 text-[11px] font-medium text-muted-foreground">
                      No promise recorded
                    </span>
                  )}
                  {activeEscalation ? (
                    <EscalationBadge
                      clientId={activeItem.client_id ?? ""}
                      clientName={activeItem.client_name ?? ""}
                      label={`Escalated: ${activeEscalation.reason}`}
                    />
                  ) : null}
                </div>
              </div>
              <button
                onClick={() => setActive(null)}
                aria-label="Close conversation detail"
                className="rounded-md p-1 text-muted-foreground hover:bg-muted"
              >
                <X className="h-4 w-4" />
              </button>
            </header>

            <div className="relative flex min-h-0 flex-1 flex-col">
              <div
                ref={chat.ref as React.RefObject<HTMLDivElement>}
                className="min-h-0 flex-1 space-y-4 overflow-y-auto p-5"
              >
                <h3 className="text-xs font-bold uppercase tracking-[0.12em] text-muted-foreground">
                  Full conversation
                </h3>
                {activeItem.messages.length === 0 ? (
                  <p className="text-sm text-muted-foreground">No messages yet.</p>
                ) : (
                  <ol className="space-y-4">
                    {withDaySeparators(
                      [
                        ...activeItem.messages.map((m) => ({
                          kind: "msg" as const,
                          at: new Date(m.ts).getTime() || 0,
                          m,
                        })),
                        ...(activeItem.escalations ?? []).map((e) => ({
                          kind: "esc" as const,
                          at: new Date(e.recorded_at).getTime() || 0,
                          reason: e.reason,
                          ref: e.ref || "",
                        })),
                      ].sort((a, b) => a.at - b.at),
                    ).map((it, i) =>
                      it.kind === "day" ? (
                        <li key={`day-${i}`}>
                          <DaySeparator at={it.at} />
                        </li>
                      ) : it.kind === "esc" ? (
                        <li
                          key={`esc-${i}`}
                          className="rounded-lg border border-destructive/30 bg-destructive/5 px-3 py-2"
                        >
                          <p className="text-[11px] font-bold uppercase tracking-[0.1em] text-destructive">
                            AI agent notified the AR team ·{" "}
                            {formatTs(new Date(it.at).toISOString())}
                          </p>
                          <p className="mt-0.5 text-sm">{it.reason}</p>
                          <RefTag refId={it.ref} className="mt-1" />
                        </li>
                      ) : (
                        ((m: SmsMessage) => (
                          <li
                            key={i}
                            className={`flex flex-col gap-1 ${m.role === "ai" ? "items-end" : "items-start"}`}
                          >
                            <div className="text-[11px] text-muted-foreground">
                              {m.role === "ai"
                                ? m.author === "ar_team"
                                  ? "AR team"
                                  : m.author === "reminder"
                                    ? "Automated reminder"
                                    : "AI agent"
                                : activeClient?.contact_person || activeItem.client_name}
                              {" · "}
                              {formatTs(m.ts)}
                            </div>
                            <div
                              className={`max-w-[80%] rounded-xl border px-3.5 py-2.5 text-sm ${m.role === "ai" && isFailed(m.status) ? "ring-2 ring-destructive " : ""}${
                                m.role === "ai" && m.author === "ar_team"
                                  ? "border-transparent bg-success text-white"
                                  : m.role === "ai"
                                    ? "border-transparent bg-primary text-primary-foreground"
                                    : "border-border bg-muted"
                              }`}
                            >
                              {m.content ? (
                                <span style={{ whiteSpace: "pre-wrap" }}>{m.content}</span>
                              ) : null}
                              {(m.media || []).map((f, fi) => (
                                <a
                                  key={fi}
                                  href={f.url}
                                  target="_blank"
                                  rel="noreferrer"
                                  className={`${m.content ? "mt-2 " : ""}flex items-center gap-2 rounded-lg bg-black/15 px-3 py-2 text-xs font-semibold underline-offset-2 hover:underline`}
                                  title="Open the attached file"
                                >
                                  <span aria-hidden="true">📎</span>
                                  <span className="truncate">{f.filename}</span>
                                  {/pdf/i.test(f.type) || /\.pdf$/i.test(f.filename) ? (
                                    <span className="ml-auto rounded bg-white/25 px-1.5 py-0.5 text-[10px]">
                                      PDF
                                    </span>
                                  ) : null}
                                </a>
                              ))}
                            </div>
                            <div className="flex flex-wrap gap-1.5">
                              {m.role === "ai" ? (
                                <DeliveryBadge status={m.status} error={m.error} />
                              ) : null}
                              {m.promise_recorded ? (
                                <span className="rounded-full bg-success/12 px-2 py-0.5 text-[10px] font-semibold text-success">
                                  Promise to Pay
                                </span>
                              ) : null}
                              {m.notified_ar ? (
                                <span className="rounded-full bg-destructive/12 px-2 py-0.5 text-[10px] font-semibold text-destructive">
                                  AR Notified
                                </span>
                              ) : null}
                            </div>
                          </li>
                        ))(it.m)
                      ),
                    )}
                  </ol>
                )}
              </div>

              <LatestButton visible={!chat.atBottom} onClick={() => chat.toBottom(true)} />
            </div>
            <div className="max-h-[55%] overflow-y-auto shrink-0 border-t border-border bg-card px-3 py-2 sm:px-4">
              <ReplyComposer
                key={activeItem.client_id}
                channel="viber"
                draftKey={activeItem.client_id}
                clientName={
                  activeClient?.client_name || activeClient?.parent_name || activeItem.client_name
                }
                phone={activeClient?.phone || activeItem.client_id}
                conversationContext={activeItem.messages.map((message) => ({
                  role: message.role === "ai" ? "assistant" : "user",
                  content: message.content,
                }))}
                onSent={() => refetch()}
              />
            </div>
          </aside>
        </>
      ) : null}
    </AppShell>
  );
}

function peso(v: number) {
  return "₱" + Number(v || 0).toLocaleString("en-PH", { minimumFractionDigits: 2 });
}
