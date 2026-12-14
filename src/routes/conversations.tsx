import { useEffect, useMemo, useState, type ReactNode } from "react";
import { createFileRoute } from "@tanstack/react-router";
import { useQuery } from "@tanstack/react-query";
import { ArrowLeft, Search, X } from "lucide-react";
import { AppShell } from "@/components/AppShell";
import { ConversationView } from "@/components/conversation/ConversationView";
import { eventLabel, splitFiles, type ConvEvent, type ConvNow } from "@/lib/conversation";
import {
  displayName,
  fullWhen,
  isUnread,
  markSeen,
  plural,
  relativeWhen,
  seenMap,
  splitQuoted,
  waitBadge,
} from "@/lib/inbox-format";

// Messages: an inbox of every client with a conversation. The list (left) and the open conversation (right) are
// both on screen and each scrolls on its own; on a phone the list and the conversation take turns.

export const Route = createFileRoute("/conversations")({
  head: () => ({ meta: [{ title: "Messages | Rare Global Food Finance Hub" }] }),
  component: () => <MessagesInbox />,
});

interface Item extends ConvNow {
  company_key: string;
  client_id: string;
  client_name: string;
  last: ConvEvent;
  match?: string;
}
type State = "" | "waiting" | "escalated" | "drafts" | "promised" | "failed" | "followup";
type Sort = "waiting" | "newest";

const STATS: [Exclude<State, "">, string, string][] = [
  ["waiting", "Needs reply", "bg-warning-soft text-warning-strong"],
  ["escalated", "Escalated", "bg-danger-soft text-danger-strong"],
  ["drafts", "AI draft to review", "bg-ai-soft text-ai-strong"],
  ["promised", "Promised to pay", "bg-success/12 text-success"],
  ["failed", "Failed send", "bg-danger-soft text-danger-strong"],
  ["followup", "Call follow-up", "bg-muted text-foreground"],
];
const CHANNELS = [
  ["", "All"],
  ["email", "Email"],
  ["sms", "SMS"],
  ["viber", "Viber"],
  ["whatsapp", "WhatsApp"],
  ["voice", "Calls"],
] as const;
const PAGE = 50;

/** Debounce a value (search as you type without a request per key). */
function useDebounced<T>(value: T, ms: number): T {
  const [v, setV] = useState(value);
  useEffect(() => {
    const t = setTimeout(() => setV(value), ms);
    return () => clearTimeout(t);
  }, [value, ms]);
  return v;
}

/** The inbox. The channel pages (WhatsApp, ...) open it already filtered to their channel. */
export function MessagesInbox({ initialChannel = "" }: { initialChannel?: string }) {
  const [state, setState] = useState<State>("");
  const [channel, setChannel] = useState(initialChannel);
  const [q, setQ] = useState("");
  const [sort, setSort] = useState<Sort>("waiting");
  const [open, setOpen] = useState<Item | null>(null);
  const [shown, setShown] = useState(PAGE);
  const [seen, setSeen] = useState<Record<string, string>>(() => seenMap());
  const query = useDebounced(q.trim(), 250);

  const { data, isLoading, error } = useQuery({
    queryKey: ["conversations", state, channel, query],
    refetchInterval: 60_000,
    refetchOnWindowFocus: true,
    queryFn: async () => {
      const p = new URLSearchParams();
      if (state) p.set("state", state);
      if (channel) p.set("channel", channel);
      if (query) p.set("q", query);
      const r = await fetch(`/api/conversations?${p}`);
      if (!r.ok) throw new Error("The inbox could not be loaded.");
      return (await r.json()) as { items: Item[]; counts: Record<string, number> };
    },
  });

  const { needs, rest } = useMemo(() => {
    const all = data?.items ?? [];
    const needs = all.filter((i) => i.waiting_since);
    needs.sort((a, b) =>
      sort === "waiting"
        ? a.waiting_since!.localeCompare(b.waiting_since!)
        : b.last.at.localeCompare(a.last.at),
    );
    return { needs, rest: all.filter((i) => !i.waiting_since) };
  }, [data, sort]);
  const restShown = rest.slice(0, Math.max(0, shown - needs.length));

  const select = (i: Item) => {
    setOpen(i);
    setSeen(markSeen(i.company_key, i.last.at));
  };
  const counts = data?.counts ?? {};
  const stats = STATS.filter(([id]) => (counts[id] ?? 0) > 0 || state === id);

  const rowList = (list: Item[]) => (
    <ul>
      {list.map((i) => (
        <Row
          key={i.company_key}
          item={i}
          selected={open?.company_key === i.company_key}
          unread={isUnread(seen, i.company_key, i.last)}
          onSelect={() => select(i)}
        />
      ))}
    </ul>
  );

  return (
    <AppShell
      fill
      title="Messages"
      subtitle="Every client's conversation, all channels in one place"
      actions={
        <div className="flex min-w-0 flex-1 gap-1.5 overflow-x-auto [scrollbar-width:none] md:max-w-[60vw] md:flex-none">
          {data
            ? stats.map(([id, label, tone]) => (
                <button
                  key={id}
                  type="button"
                  aria-pressed={state === id}
                  onClick={() => {
                    setState(state === id ? "" : id);
                    setShown(PAGE);
                  }}
                  className={`shrink-0 rounded-full px-3 py-1 text-xs font-semibold ${tone} ${
                    state === id ? "ring-2 ring-current" : ""
                  }`}
                >
                  {counts[id] ?? 0} {label}
                </button>
              ))
            : [0, 1, 2].map((k) => (
                <span key={k} className="h-6 w-24 animate-pulse rounded-full bg-muted" />
              ))}
        </div>
      }
    >
      <div className="flex min-h-0 flex-1">
        {/* List pane */}
        <section
          aria-label="Clients"
          className={`min-h-0 w-full flex-col border-r border-border md:flex md:w-80 lg:w-96 ${
            open ? "hidden" : "flex"
          }`}
        >
          <div className="space-y-2 border-b border-border p-3">
            <label className="relative block">
              <Search className="pointer-events-none absolute left-2.5 top-2.5 h-4 w-4 text-muted-foreground" />
              <input
                type="search"
                aria-label="Search clients"
                placeholder="Client, invoice # or message"
                value={q}
                onChange={(e) => {
                  setQ(e.target.value);
                  setShown(PAGE);
                }}
                className="w-full rounded-lg border border-input bg-card py-2 pl-8 pr-3 text-sm"
              />
            </label>
            <div
              role="radiogroup"
              aria-label="Channel"
              className="flex gap-0.5 overflow-x-auto rounded-lg bg-muted p-0.5 [scrollbar-width:none]"
            >
              {CHANNELS.map(([id, label]) => (
                <button
                  key={id}
                  type="button"
                  role="radio"
                  aria-checked={channel === id}
                  onClick={() => {
                    setChannel(id);
                    setShown(PAGE);
                  }}
                  className={`flex-1 whitespace-nowrap rounded-md px-2 py-1 text-xs font-semibold ${
                    channel === id ? "bg-card text-foreground shadow-sm" : "text-muted-foreground"
                  }`}
                >
                  {label}
                </button>
              ))}
            </div>
            <div className="flex items-center justify-between text-xs text-muted-foreground">
              <span>{data ? plural(data.items.length, "client") : " "}</span>
              <label className="flex items-center gap-1">
                Sort
                <select
                  aria-label="Sort clients who need a reply"
                  value={sort}
                  onChange={(e) => setSort(e.target.value as Sort)}
                  className="rounded border border-input bg-card px-1 py-0.5 text-xs"
                >
                  <option value="waiting">Longest waiting</option>
                  <option value="newest">Newest</option>
                </select>
              </label>
            </div>
          </div>

          <div className="min-h-0 flex-1 overflow-y-auto">
            {isLoading ? (
              <Skeleton />
            ) : error ? (
              <p className="p-4 text-sm text-destructive">The inbox could not be loaded.</p>
            ) : !data || data.items.length === 0 ? (
              <div className="p-6 text-center text-sm text-muted-foreground">
                <p>{query ? `No clients match “${query}”.` : "No clients here."}</p>
                <div className="mt-3 flex justify-center gap-2">
                  {query ? (
                    <button
                      type="button"
                      className="font-semibold text-primary underline"
                      onClick={() => setQ("")}
                    >
                      Clear search
                    </button>
                  ) : null}
                  {state || channel ? (
                    <button
                      type="button"
                      className="font-semibold text-primary underline"
                      onClick={() => {
                        setState("");
                        setChannel("");
                      }}
                    >
                      Clear filters
                    </button>
                  ) : null}
                </div>
              </div>
            ) : (
              <>
                {needs.length ? (
                  <>
                    <SectionHead tone="text-warning-strong">
                      Needs reply ({needs.length})
                    </SectionHead>
                    {rowList(needs)}
                  </>
                ) : null}
                {restShown.length ? (
                  <>
                    <SectionHead>All conversations</SectionHead>
                    {rowList(restShown)}
                  </>
                ) : null}
                {rest.length > restShown.length ? (
                  <button
                    type="button"
                    onClick={() => setShown(shown + PAGE)}
                    className="w-full border-t border-border py-3 text-xs font-semibold text-primary"
                  >
                    Show {Math.min(PAGE, rest.length - restShown.length)} more
                  </button>
                ) : null}
              </>
            )}
          </div>
        </section>

        {/* Conversation pane */}
        <section
          aria-label="Conversation"
          className={`min-h-0 min-w-0 flex-1 flex-col ${open ? "flex" : "hidden md:flex"}`}
        >
          {open ? (
            <>
              <ThreadHeader item={open} onBack={() => setOpen(null)} />
              <div className="min-h-0 flex-1">
                <ConversationView
                  key={open.client_id}
                  pane
                  clientId={open.client_id}
                  clientName={open.client_name}
                />
              </div>
            </>
          ) : (
            <div className="m-auto max-w-xs p-6 text-center text-sm text-muted-foreground">
              Pick a client on the left to read the conversation and reply.
            </div>
          )}
        </section>
      </div>
    </AppShell>
  );
}

function SectionHead({
  children,
  tone = "text-muted-foreground",
}: {
  children: ReactNode;
  tone?: string;
}) {
  return (
    <h2
      className={`sticky top-0 z-[1] border-b border-border bg-background/95 px-4 py-1.5 text-xs font-bold uppercase tracking-wide ${tone}`}
    >
      {children}
    </h2>
  );
}

function Row({
  item: i,
  selected,
  unread,
  onSelect,
}: {
  item: Item;
  selected: boolean;
  unread: boolean;
  onSelect: () => void;
}) {
  const preview = splitQuoted(splitFiles(i.last.text).text).body.replace(/\s+/g, " ") || "(file)";
  const who = i.last.kind === "client" ? "Client wrote" : eventLabel(i.last);
  const wait = i.waiting_since ? waitBadge(i.waiting_since) : null;
  return (
    <li data-testid="conv-row" className="border-b border-border">
      <button
        type="button"
        onClick={onSelect}
        aria-current={selected ? "true" : undefined}
        className={`relative w-full px-4 py-3 text-left hover:bg-muted/60 ${
          selected
            ? "bg-primary/8 before:absolute before:inset-y-0 before:left-0 before:w-[3px] before:bg-primary"
            : ""
        }`}
      >
        <div className="flex items-baseline justify-between gap-2">
          <span className="flex min-w-0 items-center gap-1.5">
            {unread ? (
              <span aria-label="Unread" className="h-2 w-2 shrink-0 rounded-full bg-primary" />
            ) : null}
            <span
              data-testid="name"
              className={`truncate text-sm ${unread ? "font-bold" : "font-semibold"}`}
            >
              {displayName(i.client_name)}
            </span>
          </span>
          <time
            data-testid="when"
            dateTime={i.last.at}
            title={fullWhen(i.last.at)}
            className="shrink-0 text-xs text-muted-foreground"
          >
            {relativeWhen(i.last.at)}
          </time>
        </div>
        <p className="mt-0.5 line-clamp-2 text-[13px] text-muted-foreground">
          <span className="font-medium text-foreground">{who}</span>
          <span> · {i.last.channel === "voice" ? "Call" : channelName(i.last.channel)}: </span>
          {preview}
        </p>
        {i.match ? (
          <p className="mt-0.5 truncate text-xs italic text-muted-foreground">{i.match}</p>
        ) : null}
        {wait ||
        i.open_escalations ||
        i.drafts_waiting ||
        i.active_promise ||
        i.holds ||
        i.last_failed_send ||
        i.call_followup ? (
          <div className="mt-1.5 flex flex-wrap gap-1.5 text-xs font-semibold">
            {wait ? (
              <Badge
                tone={
                  wait.urgent
                    ? "bg-danger-soft text-danger-strong"
                    : "bg-warning-soft text-warning-strong"
                }
              >
                {wait.text}
              </Badge>
            ) : null}
            {i.open_escalations ? (
              <Badge tone="bg-danger-soft text-danger-strong">Escalated</Badge>
            ) : null}
            {i.drafts_waiting ? (
              <Badge tone="bg-ai-soft text-ai-strong">{plural(i.drafts_waiting, "AI draft")}</Badge>
            ) : null}
            {i.active_promise ? (
              <Badge tone="bg-success/12 text-success">Promise {i.active_promise.date}</Badge>
            ) : null}
            {i.holds ? <Badge tone="bg-muted text-muted-foreground">On hold</Badge> : null}
            {i.call_followup ? (
              <Badge tone="bg-muted text-foreground">Couldn&apos;t reach by phone</Badge>
            ) : null}
            {i.last_failed_send ? (
              <Badge tone="bg-danger-soft text-danger-strong">Send failed</Badge>
            ) : null}
          </div>
        ) : null}
      </button>
    </li>
  );
}

const channelName = (c: string) =>
  ({ email: "Email", sms: "SMS", viber: "Viber", whatsapp: "WhatsApp" })[c] ?? c;

function Badge({ tone, children }: { tone: string; children: ReactNode }) {
  return <span className={`rounded-full px-2 py-0.5 ${tone}`}>{children}</span>;
}

function Skeleton() {
  return (
    <ul aria-label="Loading" className="divide-y divide-border">
      {Array.from({ length: 8 }, (_, k) => (
        <li key={k} className="space-y-2 px-4 py-3">
          <div className="h-3.5 w-2/3 animate-pulse rounded bg-muted" />
          <div className="h-3 w-full animate-pulse rounded bg-muted" />
        </li>
      ))}
    </ul>
  );
}

const peso = (n: number) =>
  `PHP ${n.toLocaleString("en-PH", { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;

function ThreadHeader({ item, onBack }: { item: Item; onBack: () => void }) {
  const { data } = useQuery({
    queryKey: ["client-snapshot", item.client_id],
    queryFn: async () => {
      const r = await fetch(`/api/client-snapshot?client_id=${encodeURIComponent(item.client_id)}`);
      if (!r.ok) return null;
      return (await r.json()) as {
        email?: string;
        phone?: string;
        overdue?: number;
        total?: number;
        promise?: { date: string } | null;
      };
    },
  });
  return (
    <header className="flex shrink-0 items-center gap-3 border-b border-border px-4 py-2.5">
      <button
        type="button"
        onClick={onBack}
        aria-label="Back to all clients"
        className="rounded-md p-1 hover:bg-muted md:hidden"
      >
        <ArrowLeft className="h-5 w-5" />
      </button>
      <div className="min-w-0 flex-1">
        <h2 className="truncate text-[17px] font-bold">{displayName(item.client_name)}</h2>
        <p className="truncate text-xs text-muted-foreground">
          {[
            data?.email || data?.phone,
            data?.total ? `Balance ${peso(data.total)}` : "",
            data?.overdue ? `${peso(data.overdue)} overdue` : "",
            data?.promise?.date ? `Promised ${data.promise.date}` : "",
          ]
            .filter(Boolean)
            .join(" · ")}
        </p>
      </div>
      <a
        href={`/clients/${encodeURIComponent(item.client_id)}`}
        className="shrink-0 rounded-lg border border-input px-3 py-1.5 text-xs font-semibold hover:bg-muted"
      >
        View client
      </a>
      <button
        type="button"
        onClick={onBack}
        aria-label="Close the conversation"
        title="Close"
        className="hidden rounded-md p-1 text-muted-foreground hover:bg-muted md:block"
      >
        <X className="h-4 w-4" />
      </button>
    </header>
  );
}
