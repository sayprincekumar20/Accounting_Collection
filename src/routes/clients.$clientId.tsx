import { useState, type ReactNode } from "react";
import { createFileRoute, Link, notFound } from "@tanstack/react-router";
import { useQuery } from "@tanstack/react-query";
import { MoreHorizontal } from "lucide-react";
import { AppShell } from "@/components/AppShell";
import { ChannelBadge, Panel, RefreshButton } from "@/components/collections/Bits";
import { ClientInvoices } from "@/components/collections/ClientInvoices";
import { ContactClientButton } from "@/components/collections/ContactClientDialog";
import { EscalationBadge, PromiseBadge } from "@/components/collections/ClientDetailDialogs";
import { SkeletonRows } from "@/components/collections/Skeleton";
import { RefTag } from "@/components/collections/LogCells";
import { StatementHistory } from "@/components/collections/StatementHistory";
import { ConversationView } from "@/components/conversation/ConversationView";
import { downloadCsv } from "@/lib/csv";
import { displayName } from "@/lib/inbox-format";
import { ownerName } from "@/lib/owner";
import { isActivePromise, isHold } from "@/lib/promise-state";
import {
  aging,
  BUCKET_TONE,
  channelChips,
  dayDate,
  money,
  reminderStatus,
  STATUS_LABEL,
  STATUS_TONE,
  type StatusKey,
} from "@/lib/client-list";

// One client: what they owe and how to reach them on the right, everything that happened on the left (one activity
// timeline with the reply box), so the context sits next to the action.

export const Route = createFileRoute("/clients/$clientId")({
  head: () => ({
    meta: [
      { title: "Client | Rare Global Food Collections" },
      {
        name: "description",
        content:
          "One client: balance, contacts, invoices and every reminder, reply, call, promise and escalation.",
      },
    ],
  }),
  component: ClientDetail,
});

interface ClientRow {
  client_id: string;
  client_name: string;
  parent_name: string;
  contact_person: string;
  email: string;
  phone: string;
  collection_amount: number;
  overdue_total?: number;
  due_date: string;
  status: string;
  invoice_numbers: string;
  credit_terms: string;
  credit_limit: number | null;
  pdf_file_id?: string;
  pdf_generated_at?: string;
  promise_suppressed_until?: string;
  ar_handoff_until?: string;
}
interface QueueRow {
  queue_id: string;
  client_id: string;
  preferred_channel: string;
  queue_status: string;
  collection_amount: number;
  sent_date: string;
  kind?: string;
}
interface PromiseRow {
  client_id: string;
  channel: string;
  promise_date: string;
  reason: string;
  status: string;
  recorded_at: string;
}
interface Snap {
  found: boolean;
  client_id: string;
  client_name: string;
  ar_owner: string;
  credit_terms: string;
  credit_limit: number | null;
  collection_schedule: string;
  approved_this_cycle: boolean;
  promise: { date: string; channel: string } | null;
  open_escalations: number;
}

const promiseStatus = (p: PromiseRow) =>
  isHold(p)
    ? "On hold"
    : isActivePromise(p)
      ? "Active"
      : p.status
        ? p.status[0]!.toUpperCase() + p.status.slice(1)
        : "";
function reasonLabel(reason: string) {
  const map: Record<string, string> = {
    payment_promise: "Promise to pay",
    investigation_hold: "Investigation hold",
    client_unavailable: "Client unavailable",
    business_closed_pending_review: "Business closed (pending review)",
  };
  return map[reason] ?? reason;
}
const CHANNEL_ID: Record<string, string> = {
  Email: "email",
  SMS: "sms",
  Viber: "viber",
  WhatsApp: "whatsapp",
  Call: "voice",
};

async function safeFetchJson<T>(url: string, fallback: T): Promise<T> {
  try {
    const res = await fetch(url);
    if (!res.ok) {
      console.error(`[client-detail] ${url} returned ${res.status}`);
      return fallback;
    }
    return (await res.json()) as T;
  } catch (err) {
    console.error(`[client-detail] ${url} failed:`, err);
    return fallback;
  }
}

function useClientDetail(clientId: string) {
  return useQuery({
    queryKey: ["client-detail", clientId],
    queryFn: async () => {
      const [clientsRes, queueRes, voiceRes, promisesRes] = await Promise.all([
        safeFetchJson("/api/clients-list", { clients: [] as ClientRow[] }),
        safeFetchJson("/api/reminder-queue-list", { queue: [] as QueueRow[] }),
        safeFetchJson("/api/vapi-calls-list", { calls: [] as ListedCall[] }),
        safeFetchJson("/api/promise-history", { promises: [] as PromiseRow[] }),
      ]);
      const client = ((clientsRes.clients ?? []) as ClientRow[]).find(
        (c) => c.client_id === clientId,
      );
      const queue = ((queueRes.queue ?? []) as QueueRow[]).filter((q) => q.client_id === clientId);
      // Calls and promises of this client's company (also under an earlier client_id, e.g. after a contact change).
      const companyKey = clientId.split("___")[0]!.trim().toLowerCase();
      const sameCompany = (id: string) =>
        String(id || "")
          .split("___")[0]!
          .trim()
          .toLowerCase() === companyKey;
      const promises = ((promisesRes.promises ?? []) as PromiseRow[]).filter((p) =>
        sameCompany(p.client_id),
      );
      const calls = (voiceRes.calls ?? []).filter((c: { client_id: string }) =>
        sameCompany(c.client_id),
      );
      return { client, queue, promises, calls };
    },
    refetchInterval: 14400000,
  });
}

function useSnapshot(clientId: string) {
  return useQuery({
    queryKey: ["client-snapshot", clientId],
    queryFn: async () => {
      const r = await fetch(`/api/client-snapshot?client_id=${encodeURIComponent(clientId)}`);
      if (!r.ok) throw new Error("Fetch failed");
      return (await r.json()) as Snap;
    },
    enabled: !!clientId,
  });
}

/** Back to the list as it was left (filters, sort and page are kept by the list in this tab). */
function listHref() {
  try {
    return `/clients${sessionStorage.getItem("rgf-clients-search") ?? ""}`;
  } catch {
    return "/clients";
  }
}

function ClientDetail() {
  const { clientId } = Route.useParams();
  const { data, isLoading, isFetching, isError, error, refetch } = useClientDetail(clientId);
  const { data: snap } = useSnapshot(clientId);

  if (isLoading) return <DetailSkeleton />;
  if (isError) {
    return (
      <AppShell title="Couldn't load this client" assistantInHeader>
        <div className="surface-card p-6 text-sm">
          <p className="font-semibold text-destructive">
            Something went wrong loading this client's data.
          </p>
          <p className="mt-1 text-muted-foreground">
            {error instanceof Error ? error.message : "Unknown error. Check the server logs."}
          </p>
          <button
            type="button"
            onClick={() => refetch()}
            className="mt-3 text-sm font-semibold underline"
          >
            Try again
          </button>
        </div>
      </AppShell>
    );
  }
  // A 404 only once the data loaded and no such client exists; a failed load is never "not found".
  if (!data?.client) throw notFound();
  const { client, queue, promises } = data;
  const name = displayName(client.client_name);
  const a = aging(client.due_date);
  const contact = {
    client_id: client.client_id,
    client_name: client.client_name,
    contact_person: client.contact_person,
    email: client.email,
    phone: client.phone,
  };

  return (
    <AppShell
      title={name}
      {...(client.parent_name ? { subtitle: `Branch of ${displayName(client.parent_name)}` } : {})}
      assistantInHeader
      actions={<RefreshButton isFetching={isFetching} onRefresh={() => refetch()} />}
    >
      <div className="mx-auto max-w-[1440px]">
        <div className="flex flex-wrap items-start justify-between gap-3">
          <div className="min-w-0">
            <nav aria-label="Breadcrumb" className="text-sm text-muted-foreground">
              <a href={listHref()} className="text-primary hover:underline">
                Clients
              </a>{" "}
              / <span aria-current="page">{name}</span>
            </nav>
            <p className="mt-1 text-xl font-bold tabular-nums text-primary xl:hidden">
              {money(client.collection_amount)}
            </p>
            <div className="mt-2 flex flex-wrap gap-1.5 text-xs font-semibold">
              <span className={`rounded-full px-2.5 py-0.5 ${BUCKET_TONE[a.bucket]}`}>
                {a.text}
              </span>
              {snap?.found ? (
                <>
                  <span
                    className={`rounded-full px-2.5 py-0.5 ${snap.approved_this_cycle ? "bg-success/12 text-success" : "bg-warning-soft text-warning-strong"}`}
                  >
                    {snap.approved_this_cycle ? "Approved this cycle" : "Not approved this cycle"}
                  </span>
                  {snap.promise ? (
                    <PromiseBadge
                      clientId={snap.client_id}
                      clientName={snap.client_name}
                      label={`Promise ${dayDate(snap.promise.date)}`}
                    />
                  ) : null}
                  {snap.open_escalations ? (
                    <EscalationBadge
                      clientId={snap.client_id}
                      clientName={snap.client_name}
                      label={`${snap.open_escalations} open escalation${snap.open_escalations > 1 ? "s" : ""}`}
                    />
                  ) : (
                    <span className="rounded-full bg-muted px-2.5 py-0.5 text-muted-foreground">
                      No open escalations
                    </span>
                  )}
                </>
              ) : null}
            </div>
          </div>
          <div className="flex items-center gap-2">
            <MoreMenu clientId={client.client_id} clientName={client.client_name} />
            <ContactClientButton
              client={contact}
              primary
              amountDue={client.collection_amount}
              dueDate={client.due_date}
            />
          </div>
        </div>

        <div className="mt-4 grid gap-5 xl:grid-cols-[minmax(0,1fr)_380px]">
          {/* Activity */}
          <div className="min-w-0 space-y-5">
            <Panel
              title="Activity"
              description="Reminders, replies, calls, promises and escalations, newest at the bottom"
            >
              <ConversationView
                clientId={client.client_id}
                clientName={client.client_name}
                phone={client.phone}
                email={client.email}
                tabs="kind"
                maxBodyHeight="62vh"
              />
            </Panel>
            <Fold title={`Call recordings (${data.calls.length})`}>
              <ClientCalls calls={data.calls} />
            </Fold>
            <Fold title="Full history and CSV export">
              <ClientHistory clientId={clientId} />
            </Fold>
          </div>

          {/* Account */}
          <aside
            aria-label="Account"
            className="space-y-4 xl:sticky xl:top-28 xl:max-h-[calc(100vh-8rem)] xl:self-start xl:overflow-y-auto"
          >
            <section className="surface-card p-4">
              <h2 className="text-[11px] font-semibold uppercase tracking-wider text-muted-foreground">
                Amount due
              </h2>
              <p className="mt-1 text-[28px] font-bold tabular-nums text-primary">
                {money(client.collection_amount)}
              </p>
              {client.overdue_total && client.overdue_total !== client.collection_amount ? (
                <p className="text-sm text-danger-strong">{money(client.overdue_total)} overdue</p>
              ) : null}
              <dl className="mt-3 grid grid-cols-2 gap-x-4 gap-y-2 text-sm">
                <Fact label="Due">{dayDate(client.due_date)}</Fact>
                <Fact label="Terms">
                  {snap?.credit_terms || client.credit_terms || "Not on file"}
                </Fact>
                <Fact label="Credit limit">
                  {(snap?.credit_limit ?? client.credit_limit)
                    ? money(snap?.credit_limit ?? client.credit_limit)
                    : "Not on file"}
                </Fact>
                <Fact label="Active promise">
                  {snap?.promise ? `Pay by ${dayDate(snap.promise.date)}` : "None"}
                </Fact>
              </dl>
              <p className="mt-3 text-xs">
                <StatementHistory
                  clientId={client.client_id}
                  fileId={client.pdf_file_id}
                  at={client.pdf_generated_at}
                />
              </p>
            </section>

            <section className="surface-card p-4 text-sm">
              <h2 className="text-[11px] font-semibold uppercase tracking-wider text-muted-foreground">
                Contact
              </h2>
              <p className="mt-1 font-semibold">
                {client.contact_person || "No contact person on file"}
              </p>
              <p className="text-muted-foreground">
                {client.phone || "No phone on file"} ·{" "}
                {client.email || (
                  <>
                    No email on file ·{" "}
                    <a
                      href={`/contacts?q=${encodeURIComponent(client.client_name)}`}
                      className="text-primary hover:underline"
                    >
                      Add email
                    </a>
                  </>
                )}
              </p>
              <div className="mt-2 flex flex-wrap gap-1.5">
                {channelChips(client).length ? (
                  channelChips(client).map((c) => (
                    <ChannelBadge key={c} channel={CHANNEL_ID[c] ?? c} />
                  ))
                ) : (
                  <a
                    href={`/contacts?q=${encodeURIComponent(client.client_name)}`}
                    className="text-xs font-semibold text-primary underline"
                  >
                    No usable channel: add contact details
                  </a>
                )}
              </div>
              {snap?.found ? (
                <p className="mt-2 text-xs text-muted-foreground">
                  Owner: {ownerName(snap.ar_owner) || "–"} · Schedule:{" "}
                  {snap.collection_schedule || "any day"}
                </p>
              ) : null}
            </section>

            <ClientInvoices clientId={client.client_id} compact />

            <Panel title="Payment promises">
              {promises.length === 0 ? (
                <p className="px-4 py-3 text-sm text-muted-foreground">
                  No payment promises recorded yet.
                </p>
              ) : (
                <ul className="max-h-60 divide-y divide-border overflow-y-auto text-sm">
                  {promises.map((p, i) => (
                    <li key={i} className="px-4 py-2.5">
                      <div className="flex items-center justify-between gap-2">
                        <span className="font-semibold">{reasonLabel(p.reason)}</span>
                        <span className="text-xs text-muted-foreground">{promiseStatus(p)}</span>
                      </div>
                      <p className="text-xs text-muted-foreground">
                        Pay by {dayDate(p.promise_date)} · recorded {dayDate(p.recorded_at)} ·{" "}
                        {p.channel.toLowerCase()}
                      </p>
                    </li>
                  ))}
                </ul>
              )}
            </Panel>

            <Panel title="Reminder queue">
              {queue.length === 0 ? (
                <p className="px-4 py-3 text-sm text-muted-foreground">
                  Not in this cycle's queue.
                </p>
              ) : (
                <ul className="divide-y divide-border text-sm">
                  {queue.map((q) => {
                    const st = rowStatus(q);
                    const channel = String(
                      q.preferred_channel || (q.kind === "CALL" ? "voice" : ""),
                    ).toLowerCase();
                    return (
                      <li
                        key={q.queue_id}
                        className="flex items-center justify-between gap-2 px-4 py-2.5"
                      >
                        <span className="min-w-0">
                          {channel === "voice"
                            ? "Call"
                            : channel
                              ? channel.toUpperCase() === "SMS"
                                ? "SMS"
                                : channel[0]!.toUpperCase() + channel.slice(1)
                              : "Reminder"}
                          <span className="text-muted-foreground">
                            {" "}
                            · {q.sent_date ? `sent ${dayDate(q.sent_date)}` : "not sent yet"}
                            {q.collection_amount > 0 ? ` · ${money(q.collection_amount)}` : ""}
                          </span>
                        </span>
                        <span
                          className={`shrink-0 rounded-full px-2 py-0.5 text-xs font-semibold ${STATUS_TONE[st]}`}
                        >
                          {STATUS_LABEL[st]}
                        </span>
                      </li>
                    );
                  })}
                </ul>
              )}
            </Panel>
          </aside>
        </div>
      </div>
    </AppShell>
  );
}

/** One queue row's status in the list's words. */
function rowStatus(q: QueueRow): StatusKey {
  return reminderStatus(
    {
      client_id: "",
      client_name: "",
      parent_name: "",
      contact_person: "",
      email: "",
      phone: "",
      collection_amount: 0,
      due_date: "",
      invoice_numbers: "",
    },
    [q],
  ).key;
}

function Fact({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div>
      <dt className="text-xs text-muted-foreground">{label}</dt>
      <dd className="font-semibold">{children}</dd>
    </div>
  );
}

function Fold({ title, children }: { title: string; children: ReactNode }) {
  return (
    <details className="group">
      <summary className="surface-card cursor-pointer list-none px-4 py-3 text-sm font-semibold hover:bg-muted/40 group-open:mb-3">
        {title}
      </summary>
      {children}
    </details>
  );
}

function MoreMenu({ clientId, clientName }: { clientId: string; clientName: string }) {
  const [open, setOpen] = useState(false);
  return (
    <div className="relative">
      <button
        type="button"
        aria-haspopup="menu"
        aria-expanded={open}
        onClick={() => setOpen(!open)}
        className="inline-flex h-9 items-center gap-1 rounded-lg border border-input bg-card px-3 text-sm font-semibold hover:bg-muted"
      >
        <MoreHorizontal className="h-4 w-4" /> More
      </button>
      {open ? (
        <div
          role="menu"
          className="absolute right-0 z-20 mt-1 w-56 rounded-xl border border-border bg-card p-1 text-sm shadow-lg"
          onKeyDown={(e) => e.key === "Escape" && setOpen(false)}
        >
          <a
            role="menuitem"
            href={`/conversations`}
            className="block rounded-lg px-3 py-2 hover:bg-muted"
          >
            Open Messages inbox
          </a>
          <a
            role="menuitem"
            href={`/worklist?q=${encodeURIComponent(clientName)}`}
            className="block rounded-lg px-3 py-2 hover:bg-muted"
          >
            Escalations for this client
          </a>
          <a
            role="menuitem"
            href={`/contacts?q=${encodeURIComponent(clientName)}`}
            className="block rounded-lg px-3 py-2 hover:bg-muted"
          >
            Fix contact details
          </a>
          <Link
            role="menuitem"
            to="/clients"
            className="block rounded-lg px-3 py-2 hover:bg-muted"
            data-client={clientId}
          >
            All clients
          </Link>
        </div>
      ) : null}
    </div>
  );
}

function DetailSkeleton() {
  return (
    <AppShell title="Loading client…" assistantInHeader>
      <div className="mx-auto max-w-[1440px]" aria-busy="true">
        <div className="h-4 w-48 animate-pulse rounded bg-muted" />
        <div className="mt-4 grid gap-5 xl:grid-cols-[minmax(0,1fr)_380px]">
          <div className="surface-card p-4">
            <SkeletonRows />
          </div>
          <div className="space-y-4">
            {[0, 1, 2].map((k) => (
              <div key={k} className="surface-card h-32 animate-pulse" />
            ))}
          </div>
        </div>
      </div>
    </AppShell>
  );
}

// Everything that happened with this client, newest first: reminders, calls, messages, promises,
// AR escalations (with the Cliq Ref) and failures.
interface HistoryEvent {
  at: string;
  kind: string;
  channel: string;
  title: string;
  detail: string;
  ref?: string;
  source?: string;
}
const KIND_TONE: Record<string, string> = {
  reminder: "bg-secondary text-secondary-foreground",
  call: "bg-primary/10 text-primary",
  client: "bg-muted text-foreground",
  ai: "bg-primary/10 text-primary",
  promise: "bg-success/12 text-success",
  escalation: "bg-destructive/12 text-destructive",
  failure: "bg-warning/15 text-warning",
};
function ClientHistory({ clientId }: { clientId: string }) {
  const { data, isLoading, error } = useQuery({
    queryKey: ["client-timeline", clientId],
    queryFn: async () => {
      const r = await fetch(`/api/client-timeline?client_id=${encodeURIComponent(clientId)}`);
      if (!r.ok) throw new Error("Timeline fetch failed");
      return ((await r.json()).events ?? []) as HistoryEvent[];
    },
  });
  const events = data ?? [];
  return (
    <Panel
      title="Full history"
      description="Reminders, calls, messages, promises and AR escalations, newest first"
      action={
        events.length ? (
          <button
            type="button"
            onClick={() =>
              downloadCsv(
                `history-${clientId.split("___")[0]}`,
                ["When", "Type", "Channel", "Event", "Details", "Ref", "Source"],
                events.map((e) => [
                  e.at,
                  e.kind,
                  e.channel,
                  e.title,
                  e.detail,
                  e.ref || "",
                  e.source || "",
                ]),
              )
            }
            className="rounded-md border border-border px-2.5 py-1 text-xs font-semibold hover:bg-muted"
          >
            Export CSV
          </button>
        ) : undefined
      }
    >
      {isLoading ? <SkeletonRows /> : null}
      {error ? (
        <p className="px-4 py-6 text-sm text-destructive">Could not load the history.</p>
      ) : null}
      {!isLoading && !error && events.length === 0 ? (
        <p className="px-4 py-6 text-sm text-muted-foreground">Nothing recorded yet.</p>
      ) : null}
      <ol className="max-h-[520px] divide-y divide-border overflow-y-auto">
        {events.map((e, i) => (
          <li key={i} className="px-4 py-2.5">
            <div className="flex flex-wrap items-center gap-2">
              <span
                className={`rounded-full px-2 py-0.5 text-[10px] font-bold uppercase tracking-wide ${KIND_TONE[e.kind] ?? "bg-muted"}`}
              >
                {e.title}
              </span>
              <span className="text-[11px] text-muted-foreground">
                {e.at
                  ? new Date(e.at).toLocaleString("en-PH", {
                      month: "short",
                      day: "numeric",
                      year: "numeric",
                      hour: "numeric",
                      minute: "2-digit",
                    })
                  : ""}
                {e.source ? ` · ${e.source}` : ""}
              </span>
            </div>
            {e.detail ? (
              <p className="mt-1 line-clamp-4 whitespace-pre-line text-sm">{e.detail}</p>
            ) : null}
            <RefTag refId={e.ref} className="mt-1" />
          </li>
        ))}
      </ol>
    </Panel>
  );
}

// Every call to this client (weekly run, /call from Cliq, retries): outcome, summary, and the full
// transcript + recording on demand (loaded only when opened, so the page stays fast).
/** A call of /api/vapi-calls-list. */
interface ListedCall extends CallItem {
  client_id: string;
  preview?: string;
}

interface CallItem {
  call_id: string;
  startedAt: string;
  endedAt: string;
  endedReason: string;
  status: string;
  callSummary?: string;
  satisfactionOverall?: number | null;
  assistantName?: string;
  triggerSource?: string;
  requestedBy?: string;
}
const CALL_OUTCOME: Record<string, string> = {
  "customer-ended-call": "Answered (client ended)",
  "assistant-ended-call": "Answered (Grace ended)",
  "customer-did-not-answer": "No answer",
  "customer-busy": "Busy / declined",
  "silence-timed-out": "No response (silence)",
  voicemail: "Voicemail",
  "twilio-failed-to-connect-call": "Line failed",
};
function ClientCalls({ calls }: { calls: CallItem[] }) {
  const [open, setOpen] = useState<string | null>(null);
  const sorted = [...calls].sort(
    (a, b) => new Date(b.startedAt).getTime() - new Date(a.startedAt).getTime(),
  );
  const src = (c: CallItem) => {
    const t = String(c.triggerSource || "").toUpperCase();
    if (t === "CLIQ_CALL") return "/call" + (c.requestedBy ? " · " + c.requestedBy : "");
    if (t === "RETRY") return "Automatic retry";
    return t ? "Weekly run" : "";
  };
  return (
    <Panel
      title={`Calls (${sorted.length})`}
      description="Every call by Grace, newest first: outcome, summary, transcript and recording"
    >
      {sorted.length === 0 ? (
        <p className="px-4 py-6 text-sm text-muted-foreground">No calls in the last 14 days.</p>
      ) : null}
      <ul className="divide-y divide-border">
        {sorted.map((c) => {
          const secs =
            c.endedAt && c.startedAt
              ? Math.max(
                  0,
                  Math.round(
                    (new Date(c.endedAt).getTime() - new Date(c.startedAt).getTime()) / 1000,
                  ),
                )
              : 0;
          return (
            <li key={c.call_id} className="px-4 py-3">
              <div className="flex flex-wrap items-center gap-2 text-xs">
                <span className="font-semibold">
                  {c.startedAt
                    ? new Date(c.startedAt).toLocaleString("en-PH", {
                        month: "short",
                        day: "numeric",
                        hour: "numeric",
                        minute: "2-digit",
                      })
                    : ""}
                </span>
                <span className="rounded-full bg-muted px-2 py-0.5 font-semibold">
                  {CALL_OUTCOME[c.endedReason] || c.endedReason || c.status}
                </span>
                {secs ? (
                  <span className="text-muted-foreground">
                    {Math.floor(secs / 60)}m {secs % 60}s
                  </span>
                ) : null}
                {src(c) ? <span className="text-muted-foreground">· {src(c)}</span> : null}
                {c.assistantName ? (
                  <span className="text-muted-foreground">· {c.assistantName}</span>
                ) : null}
                {c.satisfactionOverall != null ? (
                  <span className="text-muted-foreground">
                    · satisfaction {c.satisfactionOverall}/5
                  </span>
                ) : null}
              </div>
              {c.callSummary ? <p className="mt-1 text-sm">{c.callSummary}</p> : null}
              <button
                type="button"
                onClick={() => setOpen(open === c.call_id ? null : c.call_id)}
                className="mt-1.5 rounded-md border border-border px-2 py-0.5 text-xs font-semibold hover:bg-muted"
              >
                {open === c.call_id ? "Hide transcript" : "Transcript & recording"}
              </button>
              {open === c.call_id ? <CallTranscript callId={c.call_id} /> : null}
            </li>
          );
        })}
      </ul>
    </Panel>
  );
}
function CallTranscript({ callId }: { callId: string }) {
  const { data, isLoading, error } = useQuery({
    queryKey: ["vapi-call-detail", callId],
    queryFn: async () => {
      const r = await fetch(`/api/vapi-call-detail?callId=${encodeURIComponent(callId)}`);
      if (!r.ok) throw new Error("Call detail fetch failed");
      return (await r.json()) as {
        recordingUrl?: string;
        turns?: { role: string; text: string }[];
      };
    },
  });
  if (isLoading) return <p className="mt-2 text-xs text-muted-foreground">Loading…</p>;
  if (error || !data)
    return <p className="mt-2 text-xs text-destructive">Could not load this call.</p>;
  return (
    <div className="mt-2 space-y-2 rounded-lg bg-muted/40 p-3">
      {data.recordingUrl ? (
        <audio controls preload="none" src={data.recordingUrl} className="w-full" />
      ) : (
        <p className="text-xs text-muted-foreground">No recording for this call.</p>
      )}
      {(data.turns ?? []).length ? (
        <ol className="max-h-72 space-y-1 overflow-y-auto text-sm">
          {(data.turns ?? []).map((t, i) => (
            <li key={i}>
              <span className="font-semibold">{t.role === "client" ? "Client" : "Grace"}:</span>{" "}
              {t.text}
            </li>
          ))}
        </ol>
      ) : (
        <p className="text-xs text-muted-foreground">
          No conversation (the call was not answered).
        </p>
      )}
    </div>
  );
}
