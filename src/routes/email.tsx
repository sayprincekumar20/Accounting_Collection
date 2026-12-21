import { isActiveEscalation, isOpenPromiseOrHold } from "@/lib/promise-state";
import { useOpenFromLink } from "@/components/collections/open-from-link";
import type React from "react";
import { createFileRoute } from "@tanstack/react-router";
import { useQuery } from "@tanstack/react-query";
import { useEffect, useMemo, useState } from "react";
import { X } from "lucide-react";
import { AppShell } from "@/components/AppShell";
import { StatCard, ChannelBadge, RefreshButton } from "@/components/collections/Bits";
import {
  ConversationStatus,
  SummaryCell,
  PromiseCell,
  EscalatedCell,
  RefTag,
  type LastFrom,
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

export const Route = createFileRoute("/email")({
  head: () => ({
    meta: [
      { title: "Email Inbox | Rare Global Food Finance Hub" },
      {
        name: "description",
        content:
          "Real Gmail threads for every overdue client — subject, sender, timestamps and full message body in one collections inbox.",
      },
      { property: "og:title", content: "Email Inbox | Rare Global Food Finance Hub" },
      {
        property: "og:description",
        content: "Live Gmail conversation history for overdue collections follow-ups.",
      },
      { property: "og:type", content: "website" },
      { name: "twitter:card", content: "summary" },
    ],
  }),
  component: EmailInbox,
});

interface ThreadListItem {
  client_id: string;
  client_name: string | null;
  contact_person: string;
  thread_id: string;
  notified_ar: boolean;
  promise_recorded: boolean;
  message_count: number;
  lastMessagePreview: string;
  lastDirection: string;
  lastMessageAt: string;
  clientReplyCount?: number;
  lastFrom?: LastFrom;
  lastClientPreview?: string;
  lastClientAt?: string;
  lastOurPreview?: string;
  bounced?: boolean;
  sendFailed?: boolean;
}
interface ThreadAttachment {
  filename: string;
  mimeType: string;
  size: number;
  attachmentId: string;
  messageId: string;
}
interface ThreadMessage {
  messageId: string;
  from: string;
  to: string;
  subject: string;
  date: string;
  body: string;
  quotedBody: string | null;
  attachments: ThreadAttachment[];
  direction: "inbound" | "outbound";
  author?: string;
}
interface ThreadDetail {
  threadId: string;
  subject: string;
  messages: ThreadMessage[];
  escalations?: { reason: string; recorded_at: string; channel: string; ref?: string }[];
}
interface ClientRow {
  client_id: string;
  client_name: string | null;
  parent_name: string | null;
  contact_person: string;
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
function peso(v: number) {
  return "PHP " + Number(v || 0).toLocaleString("en-PH", { minimumFractionDigits: 2 });
}
function shortId(id: string) {
  if (!id) return "—";
  return id.length > 8 ? `${id.slice(0, 4)}…${id.slice(-4)}` : id;
}
function shortDate(value: string | null | undefined) {
  if (!value) return "—";
  try {
    return new Date(value).toLocaleDateString("en-PH", {
      month: "short",
      day: "numeric",
      year: "numeric",
    });
  } catch {
    return value;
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
function latestFor<T extends { client_id: string; channel: string; recorded_at: string }>(
  rows: T[],
  clientId: string,
  channel: string,
): T | undefined {
  return rows
    .filter(
      (r) => r.client_id === clientId && String(r.channel).toLowerCase() === channel.toLowerCase(),
    )
    .sort((a, b) => new Date(b.recorded_at).getTime() - new Date(a.recorded_at).getTime())[0];
}

function useThreadsList() {
  return useQuery({
    queryKey: ["gmail-threads-list"],
    queryFn: async () => {
      const r = await fetch("/api/gmail-threads-list");
      if (!r.ok) {
        const body = (await r.json().catch(() => ({}))) as { detail?: string };
        throw new Error(body.detail || "Email threads fetch failed");
      }
      const d = await r.json();
      return { threads: (d.threads ?? []) as ThreadListItem[], truncated: !!d.truncated };
    },
    refetchInterval: 60000,
    refetchIntervalInBackground: false,
  });
}
function useThreadDetail(threadId: string | null) {
  return useQuery({
    queryKey: ["gmail-thread-detail", threadId],
    queryFn: async () => {
      const r = await fetch(`/api/gmail-thread-detail?threadId=${encodeURIComponent(threadId!)}`);
      if (!r.ok) {
        const body = (await r.json().catch(() => ({}))) as { error?: string; detail?: string };
        throw new Error(body.detail || body.error || "Thread detail fetch failed");
      }
      return (await r.json()) as ThreadDetail;
    },
    enabled: !!threadId,
    refetchInterval: threadId ? 15000 : false,
    refetchIntervalInBackground: false,
  });
}
function useEmailSidebar() {
  return useQuery({
    queryKey: ["email-sidebar-data"],
    queryFn: async () => {
      const [clientsRes, pRes, eRes, qRes] = await Promise.all([
        fetch("/api/clients-list").then((r) => r.json()),
        fetch("/api/promise-history").then((r) => r.json()),
        fetch("/api/escalations").then((r) => r.json()),
        fetch("/api/reminder-queue-list")
          .then((r) => r.json())
          .catch(() => ({ queue: [] })),
      ]);
      return {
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
    refetchInterval: 60000,
    refetchIntervalInBackground: false,
  });
}

function MessageBody({ body }: { body: string }) {
  // extractBody (backend) always returns safe-to-render markup: either genuine
  // HTML from a text/html MIME part (typically a fragment like <div>...</div>,
  // never a full document with <html>/<!DOCTYPE> -- which is exactly what the
  // old isHtmlBody() check required, causing it to fail for nearly every real
  // email and fall through to a plain <p> that showed raw HTML tags as
  // visible text), or pre-escaped plain text wrapped in <pre>. Always
  // rendering through the sandboxed iframe is correct for both cases.
  return (
    <iframe
      title="email-body"
      // Inline images ("cid:" references) cannot load here and showed as broken icons; the same
      // images are listed as attachments below the message.
      srcDoc={
        "<style>html,body{margin:0;padding:0;font:14px/1.55 system-ui,-apple-system,'Segoe UI',sans-serif;color:#1f2937;overflow-wrap:anywhere}img{max-width:100%;height:auto}pre{white-space:pre-wrap;font:inherit;margin:0}p{margin:0 0 .6em}</style>" +
        body.replace(/<img\b[^>]*\bsrc=["']cid:[^"']*["'][^>]*>/gi, "")
      }
      // allow-same-origin (NO allow-scripts): scripts in emails still cannot run, but the dashboard can
      // measure the email's height, so each message is as tall as its content (no empty gaps).
      sandbox="allow-same-origin"
      className="w-full border-0"
      style={{ height: "24px" }}
      onLoad={(e) => {
        const el = e.currentTarget;
        try {
          const h = el.contentWindow?.document.body.scrollHeight;
          if (h) el.style.height = h + 4 + "px";
        } catch {
          /* ignore */
        }
      }}
    />
  );
}

function QuotedText({ quotedBody }: { quotedBody: string }) {
  const [open, setOpen] = useState(false);
  return (
    <div className="mt-2">
      <button
        onClick={() => setOpen((v) => !v)}
        className="rounded border border-border bg-muted px-2 py-0.5 text-xs text-muted-foreground hover:bg-accent"
        aria-expanded={open}
      >
        {open ? "Hide quoted text" : "•••"}
      </button>
      {open ? (
        <div className="mt-2 border-l-2 border-border pl-3">
          <MessageBody body={quotedBody} />
        </div>
      ) : null}
    </div>
  );
}

function EmailInbox() {
  const { data: threadsData, isLoading, isFetching, error, refetch } = useThreadsList();
  const { data: sidebar, refetch: refetchSidebar } = useEmailSidebar();
  const clients = sidebar?.clients ?? [];
  const promises = sidebar?.promises ?? [];
  const escalations = sidebar?.escalations ?? [];
  const sourceByClient = new Map((sidebar?.queue ?? []).map((q) => [q.client_id, q]));
  const [filters, setFilters, clearFilters] = useLogFilters("email");

  const [active, setActive] = useState<string | null>(null);

  const threads = useMemo(
    () =>
      (threadsData?.threads ?? [])
        .slice()
        .sort((a, b) => new Date(b.lastMessageAt).getTime() - new Date(a.lastMessageAt).getTime()),
    [threadsData],
  );

  // ?open=<thread id> (from the Contact button on Clients): open that email thread.
  useOpenFromLink(!!threadsData, (threadId) => {
    if (threads.some((t) => t.thread_id === threadId)) setActive(threadId);
  });
  const activeItem = threads.find((t) => t.thread_id === active) ?? null;
  const {
    data: detail,
    isLoading: detailLoading,
    refetch: refetchThread,
  } = useThreadDetail(activeItem?.thread_id ?? null);
  const messages = detail?.messages ?? [];
  // One timeline: thread messages plus the AI agents' "notified AR team" events, by time.
  const timeline: (
    | { kind: "msg"; at: number; m: ThreadMessage }
    | { kind: "esc"; at: number; reason: string; ref: string }
  )[] = [
    ...messages.map((m) => ({ kind: "msg" as const, at: new Date(m.date).getTime() || 0, m })),
    ...(detail?.escalations ?? []).map((e) => ({
      kind: "esc" as const,
      at: new Date(e.recorded_at).getTime() || 0,
      reason: e.reason,
      ref: e.ref || "",
    })),
  ].sort((a, b) => a.at - b.at);
  // WhatsApp-style: open at the latest message, follow new ones, 'Latest' button when scrolled up.
  const chat = useChatScroll(activeItem?.thread_id ?? null, timeline.length);

  function findClient(clientId: string, clientName: string | null | undefined) {
    const matchingId = clients.find((cl) => cl.client_id === clientId);
    if (matchingId) return matchingId;

    const normalizedName = String(clientName ?? "")
      .trim()
      .toLowerCase();
    if (!normalizedName) return undefined;

    return clients.find((cl) => {
      const candidateName = String(cl.client_name ?? "")
        .trim()
        .toLowerCase();
      return (
        candidateName &&
        (candidateName.includes(normalizedName) || normalizedName.includes(candidateName))
      );
    });
  }

  const activeClient = activeItem
    ? findClient(activeItem.client_id, activeItem.client_name)
    : undefined;
  const activePromise =
    activeItem && activeClient ? latestFor(promises, activeClient.client_id, "email") : undefined;
  const activeEscalation =
    activeItem && activeClient
      ? latestFor(escalations, activeClient.client_id, "email")
      : undefined;

  useEffect(() => {
    if (!activeItem) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") setActive(null);
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [activeItem]);

  // "Client replied" = the client has written at least once in the thread (does not flip back
  // when the AI answers). "Needs answer" = the client wrote last and nothing was sent after.
  const replied = threads.filter(
    (t) => (t.clientReplyCount ?? (t.lastDirection === "inbound" ? 1 : 0)) > 0,
  ).length;
  const needsAnswer = threads.filter(
    (t) => (t.lastFrom || (t.lastDirection === "inbound" ? "client" : "us")) === "client",
  ).length;
  const promiseCount = threads.filter((t) => t.promise_recorded).length;

  // Same filter rules on every channel tab (search, status, period, source).
  const rowFor = (t: ThreadListItem): FilterableRow => {
    const client = findClient(t.client_id, t.client_name);
    const q = sourceByClient.get(t.client_id);
    return {
      name: client?.parent_name || client?.client_name || t.client_name || "",
      contact: t.contact_person || client?.contact_person,
      extra: `${client?.email || ""} ${t.client_id}`,
      clientReplies: t.clientReplyCount ?? (t.lastDirection === "inbound" ? 1 : 0),
      lastFrom: t.lastFrom || (t.lastDirection === "inbound" ? "client" : "us"),
      bounced: !!t.bounced || !!t.sendFailed,
      hasPromise:
        !!(client && latestFor(promises, client.client_id, "email")) || t.promise_recorded,
      hasEscalation:
        !!(client && latestFor(escalations, client.client_id, "email")) || t.notified_ar,
      lastActivity: t.lastMessageAt,
      source: q?.trigger_source,
    };
  };
  const visible = threads.filter((t) => matchesLogFilters(rowFor(t), filters));
  const toggleStatus = (st: "replied" | "needs_answer" | "promised") =>
    setFilters({ status: filters.status === st ? "all" : st });

  return (
    <AppShell
      title="To do"
      subtitle="Email: conversations with clients by email"
      actions={
        <RefreshButton
          isFetching={isFetching}
          onRefresh={() => {
            refetch();
            refetchSidebar();
          }}
        />
      }
    >
      <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
        <StatCard label="Total threads" value={String(threads.length)} tone="primary" />
        <StatCard
          label="Client replied"
          value={String(replied)}
          hint={`${threads.length - replied} with no reply yet`}
          onClick={() => toggleStatus("replied")}
          active={filters.status === "replied"}
        />
        <StatCard
          label="Needs answer"
          value={String(needsAnswer)}
          hint="Client wrote last"
          onClick={() => toggleStatus("needs_answer")}
          active={filters.status === "needs_answer"}
        />
        <StatCard
          label="Promises to pay"
          value={String(promiseCount)}
          hint="Confirmed by email"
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
          total={threads.length}
        />
      </div>
      {threadsData?.truncated ? (
        <p className="mt-2 text-xs text-muted-foreground">
          Showing the most recent email threads of the last 30 days. Older threads are still in
          Gmail.
        </p>
      ) : null}

      <section className="surface-card mt-5 overflow-hidden">
        <header className="flex flex-wrap items-center justify-between gap-2 border-b border-border px-4 py-3">
          <h2 className="text-sm font-bold uppercase tracking-[0.1em]">Threads</h2>
          <span className="text-xs text-muted-foreground">
            {visible.length === threads.length
              ? `${threads.length} logged`
              : `${visible.length} of ${threads.length} shown`}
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
              {visible.map((t) => {
                const client = findClient(t.client_id, t.client_name);
                const src = sourceByClient.get(t.client_id);
                const promise = client ? latestFor(promises, client.client_id, "email") : undefined;
                const escalation = client
                  ? latestFor(escalations, client.client_id, "email")
                  : undefined;
                return (
                  <tr
                    key={t.thread_id || `${t.client_id}-${t.lastMessageAt}`}
                    onClick={() => (t.thread_id ? setActive(t.thread_id) : undefined)}
                    title={
                      t.sendFailed
                        ? "Gmail refused this email, so there is no thread to open"
                        : undefined
                    }
                    className={`transition-colors ${t.thread_id ? "cursor-pointer" : "cursor-default"} ${
                      t.thread_id && t.thread_id === active ? "bg-secondary" : "hover:bg-muted"
                    }`}
                  >
                    <td className="px-4 py-3">
                      <span className="block truncate font-medium">
                        {client?.parent_name || client?.client_name || t.client_name}
                      </span>
                    </td>
                    <td className="px-4 py-3">
                      <span className="block truncate font-medium">
                        {client?.contact_person || t.contact_person || t.client_name}
                      </span>
                      <span className="block text-[11px] text-muted-foreground">
                        {client?.email || "—"}
                      </span>
                    </td>
                    <td className="px-4 py-3">
                      <ConversationStatus
                        clientReplies={
                          t.clientReplyCount ?? (t.lastDirection === "inbound" ? 1 : 0)
                        }
                        lastFrom={t.lastFrom || (t.lastDirection === "inbound" ? "client" : "us")}
                        bounced={!!t.bounced}
                        failed={!!t.sendFailed}
                      />
                    </td>
                    <td className="px-4 py-3">
                      <SummaryCell
                        clientText={
                          t.lastClientPreview ??
                          (t.lastDirection === "inbound" ? t.lastMessagePreview : "")
                        }
                        ourText={t.lastOurPreview ?? t.lastMessagePreview}
                      />
                    </td>
                    <td className="px-4 py-3">
                      <PromiseCell promise={promise} />
                    </td>
                    <td className="px-4 py-3">
                      <EscalatedCell escalation={escalation} />
                    </td>
                    <td className="px-4 py-3 whitespace-nowrap text-muted-foreground">
                      {formatTs(t.lastMessageAt)}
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
                      {shortId(t.thread_id)}
                    </td>
                  </tr>
                );
              })}
              {isLoading ? (
                <tr>
                  <td colSpan={8} className="px-4 py-8 text-center text-sm text-muted-foreground">
                    Loading Gmail threads…
                  </td>
                </tr>
              ) : null}
              {error ? (
                <tr>
                  <td colSpan={8} className="px-4 py-8 text-center text-sm text-destructive">
                    Could not load Gmail threads.
                    {error instanceof Error && error.message !== "Email threads fetch failed" ? (
                      <span className="mt-1 block text-xs text-muted-foreground">
                        {error.message}
                      </span>
                    ) : null}
                  </td>
                </tr>
              ) : null}
              {!isLoading && !error && threads.length === 0 ? (
                <tr>
                  <td colSpan={8} className="px-4 py-8 text-center text-sm text-muted-foreground">
                    No Email activity logged yet.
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
            aria-label="Thread detail"
            className="fixed inset-y-0 right-0 z-[60] flex w-full max-w-2xl flex-col overflow-hidden border-l border-border bg-card shadow-2xl animate-in slide-in-from-right duration-200"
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
                  {detail?.subject ? (
                    <div>
                      <span className="font-semibold text-foreground">Subject:</span>{" "}
                      {detail.subject}
                    </div>
                  ) : null}
                  {activeClient ? (
                    <div>
                      <span className="font-semibold text-foreground">Outstanding:</span>{" "}
                      {peso(activeClient.collection_amount)} · due{" "}
                      {shortDate(activeClient.due_date)}
                    </div>
                  ) : null}
                </dl>
                <div className="mt-2 flex flex-wrap items-center gap-2">
                  <ChannelBadge channel="email" />
                  <span className="rounded-full bg-muted px-3 py-1 text-xs font-semibold tabular-nums">
                    {messages.length} message{messages.length === 1 ? "" : "s"}
                  </span>
                  {activePromise ? (
                    <PromiseBadge
                      clientId={activeItem.client_id ?? ""}
                      clientName={activeItem.client_name ?? ""}
                      label={`Promised ${shortDate(activePromise.promise_date)} · ${reasonLabel(activePromise.reason)}`}
                    />
                  ) : null}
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
                aria-label="Close thread detail"
                className="rounded-md p-1 text-muted-foreground hover:bg-muted"
              >
                <X className="h-4 w-4" />
              </button>
            </header>

            <div className="relative flex min-h-0 flex-1 flex-col">
              <ol
                ref={chat.ref as React.RefObject<HTMLOListElement>}
                className="min-h-0 flex-1 divide-y divide-border overflow-y-auto"
              >
                {withDaySeparators(timeline).map((item, idx) => {
                  if (item.kind === "day") {
                    return (
                      <li key={`day-${idx}`} className="border-0 bg-transparent px-5 py-1">
                        <DaySeparator at={item.at} />
                      </li>
                    );
                  }
                  if (item.kind === "esc") {
                    return (
                      <li key={`esc-${idx}`} className="bg-destructive/5 px-5 py-3">
                        <p className="text-[11px] font-bold uppercase tracking-[0.1em] text-destructive">
                          AI agent notified the AR team ·{" "}
                          {formatTs(new Date(item.at).toISOString())}
                        </p>
                        <p className="mt-1 text-sm">{item.reason}</p>
                        <RefTag refId={item.ref} className="mt-1" />
                      </li>
                    );
                  }
                  const m = item.m;
                  const outbound = m.direction === "outbound";
                  const name = (m.from.split("<")[0] || m.from).replace(/"/g, "").trim() || m.from;
                  const initial = name.charAt(0).toUpperCase();
                  return (
                    <li key={m.messageId} className="px-5 py-4">
                      <div className="flex items-start gap-3">
                        <span
                          className="mt-0.5 flex h-9 w-9 shrink-0 items-center justify-center rounded-full text-sm font-bold"
                          style={{
                            color: outbound ? "var(--primary-foreground)" : "var(--foreground)",
                            backgroundColor: outbound
                              ? "var(--primary)"
                              : "color-mix(in oklab, var(--foreground) 10%, transparent)",
                          }}
                        >
                          {initial}
                        </span>
                        <div className="min-w-0 flex-1">
                          <div className="flex flex-wrap items-baseline gap-x-2">
                            <span className="truncate text-sm font-semibold">{name}</span>
                            <AuthorBadge author={m.author} />
                            <span className="truncate text-xs text-muted-foreground">{m.from}</span>
                            <span className="ml-auto shrink-0 text-xs text-muted-foreground">
                              {formatTs(m.date)}
                            </span>
                          </div>
                          <p className="mt-0.5 text-xs text-muted-foreground">to {m.to}</p>
                          <div className="mt-3 text-sm leading-relaxed">
                            <MessageBody body={m.body} />
                            {m.quotedBody ? <QuotedText quotedBody={m.quotedBody} /> : null}
                          </div>
                          {m.attachments?.length ? (
                            <div className="mt-3 flex flex-wrap gap-2">
                              {m.attachments.map((a) => (
                                <a
                                  key={a.attachmentId}
                                  href={`/api/gmail-attachment?messageId=${encodeURIComponent(a.messageId)}&attachmentId=${encodeURIComponent(a.attachmentId)}&filename=${encodeURIComponent(a.filename)}&mimeType=${encodeURIComponent(a.mimeType)}`}
                                  target="_blank"
                                  rel="noopener noreferrer"
                                  className="rounded-lg border border-border bg-muted px-2.5 py-1 text-xs hover:bg-accent hover:underline"
                                >
                                  📎 {a.filename}
                                </a>
                              ))}
                            </div>
                          ) : null}
                        </div>
                      </div>
                    </li>
                  );
                })}
                {detailLoading ? (
                  <li className="px-5 py-6 text-sm text-muted-foreground">
                    Loading thread from Gmail…
                  </li>
                ) : null}
                {!detailLoading && messages.length === 0 ? (
                  <li className="px-5 py-6 text-sm text-muted-foreground">Nothing to show.</li>
                ) : null}
              </ol>
              <LatestButton visible={!chat.atBottom} onClick={() => chat.toBottom(true)} />
            </div>

            <div className="max-h-[55%] shrink-0 overflow-y-auto border-t border-border bg-card px-3 py-2 sm:px-4">
              <ReplyComposer
                key={activeItem.thread_id ?? ""}
                channel="email"
                draftKey={activeItem.thread_id ?? undefined}
                clientName={
                  activeClient?.client_name ??
                  activeClient?.parent_name ??
                  activeItem.client_name ??
                  "Client"
                }
                email={activeClient?.email ?? ""}
                subject={detail?.subject ?? "(no subject)"}
                threadId={activeItem.thread_id ?? undefined}
                conversationContext={messages.map((message) => ({
                  role: message.direction === "outbound" ? "assistant" : "user",
                  content: message.body,
                }))}
                onSent={() => {
                  refetch();
                  refetchSidebar();
                  refetchThread();
                }}
              />
            </div>
          </aside>
        </>
      ) : null}
    </AppShell>
  );
}

// Who wrote a message: client, automated reminder, AI agent, a person in AR, or a delivery failure.
const AUTHOR_LABEL: Record<string, { label: string; tone: string }> = {
  client: { label: "Client", tone: "bg-muted text-foreground" },
  reminder: { label: "Automated reminder", tone: "bg-secondary text-secondary-foreground" },
  ai: { label: "AI agent", tone: "bg-primary/10 text-primary" },
  ar_team: { label: "AR team", tone: "bg-success/12 text-success" },
  system: { label: "Delivery failure", tone: "bg-destructive/12 text-destructive" },
};
function AuthorBadge({ author }: { author?: string | undefined }) {
  const a = author ? AUTHOR_LABEL[author] : undefined;
  if (!a) return null;
  return (
    <span
      className={`rounded-full px-2 py-0.5 text-[10px] font-bold uppercase tracking-wide ${a.tone}`}
    >
      {a.label}
    </span>
  );
}
