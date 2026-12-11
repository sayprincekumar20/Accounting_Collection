import { useState } from "react";
import { createFileRoute } from "@tanstack/react-router";
import { useQuery } from "@tanstack/react-query";
import { AppShell } from "@/components/AppShell";
import { ConversationView } from "@/components/conversation/ConversationView";
import { eventLabel, splitFiles, timeOf, type ConvEvent, type ConvNow } from "@/lib/conversation";

// Messages: every client with a conversation, one row each, those waiting for an answer from us first. Clicking a
// client opens its whole conversation (all channels) beside the list.

export const Route = createFileRoute("/conversations")({
  head: () => ({ meta: [{ title: "Messages | Rare Global Food" }] }),
  component: ConversationsPage,
});

interface Item extends ConvNow {
  company_key: string;
  client_id: string;
  client_name: string;
  last: ConvEvent;
}
type State = "" | "waiting" | "escalated" | "drafts" | "promised" | "failed";
const CARDS: [Exclude<State, "">, string][] = [
  ["waiting", "Waiting for AR"],
  ["escalated", "Open escalations"],
  ["drafts", "AI drafts"],
  ["promised", "Active promises"],
  ["failed", "Failed sends"],
];
const CHANNELS = [
  ["", "All channels"],
  ["email", "Email"],
  ["sms", "SMS"],
  ["viber", "Viber"],
  ["whatsapp", "WhatsApp"],
  ["voice", "Calls"],
] as const;

const waited = (iso: string) => {
  const h = Math.max(0, Math.round((Date.now() - new Date(iso).getTime()) / 3_600_000));
  return h < 48 ? `${h} h` : `${Math.round(h / 24)} d`;
};

/** Waiting for us first (longest first), then the rest as the backend ordered them (latest activity first). */
function inboxOrder(items: Item[]): Item[] {
  const waiting = items
    .filter((i) => i.waiting_since)
    .sort((a, b) => a.waiting_since!.localeCompare(b.waiting_since!));
  return [...waiting, ...items.filter((i) => !i.waiting_since)];
}

function ConversationsPage() {
  const [state, setState] = useState<State>("");
  const [channel, setChannel] = useState("");
  const [q, setQ] = useState("");
  const [open, setOpen] = useState<Item | null>(null);
  const { data, isLoading, error } = useQuery({
    queryKey: ["conversations", state, channel, q],
    queryFn: async () => {
      const p = new URLSearchParams();
      if (state) p.set("state", state);
      if (channel) p.set("channel", channel);
      if (q.trim()) p.set("q", q.trim());
      const r = await fetch(`/api/conversations?${p}`);
      if (!r.ok) throw new Error("The inbox could not be loaded.");
      return (await r.json()) as { items: Item[]; counts: Record<string, number> };
    },
  });
  const items = inboxOrder(data?.items ?? []);

  return (
    <AppShell title="Messages" subtitle="Every client's conversation, all channels in one place">
      <div className="grid gap-3 sm:grid-cols-3 xl:grid-cols-5">
        {CARDS.map(([id, label]) => (
          <button
            key={id}
            type="button"
            onClick={() => setState(state === id ? "" : id)}
            className={`surface-card px-4 py-3 text-left ${state === id ? "ring-2 ring-primary" : ""}`}
          >
            <span className="block text-[11px] uppercase tracking-wider text-muted-foreground">
              {label}
            </span>
            <span className="text-2xl font-semibold">{data?.counts[id] ?? "–"}</span>
            <span className="ml-1 text-xs text-muted-foreground">clients</span>
          </button>
        ))}
      </div>

      <div className="mt-4 flex flex-wrap items-center gap-2">
        <select
          aria-label="Channel"
          value={channel}
          onChange={(e) => setChannel(e.target.value)}
          className="rounded-lg border border-input bg-card px-2 py-1.5 text-sm"
        >
          {CHANNELS.map(([id, label]) => (
            <option key={id} value={id}>
              {label}
            </option>
          ))}
        </select>
        <input
          type="search"
          placeholder="Search a client"
          value={q}
          onChange={(e) => setQ(e.target.value)}
          className="min-w-56 rounded-lg border border-input bg-card px-3 py-1.5 text-sm"
        />
        {state ? (
          <button type="button" className="text-xs underline" onClick={() => setState("")}>
            Show all clients
          </button>
        ) : null}
      </div>

      <div
        className={`mt-4 grid gap-4 ${open ? "xl:grid-cols-[minmax(0,2fr)_minmax(0,3fr)]" : ""}`}
      >
        <div className="surface-card overflow-hidden">
          {isLoading ? (
            <p className="p-4 text-sm text-muted-foreground">Loading…</p>
          ) : error ? (
            <p className="p-4 text-sm text-destructive">The inbox could not be loaded.</p>
          ) : items.length === 0 ? (
            <p className="p-4 text-sm text-muted-foreground">No clients here.</p>
          ) : (
            <ul className="divide-y divide-border">
              {items.map((i) => (
                <li key={i.company_key} data-testid="conv-row">
                  <button
                    type="button"
                    onClick={() => setOpen(i)}
                    className={`w-full px-4 py-3 text-left hover:bg-muted ${
                      open?.company_key === i.company_key ? "bg-muted" : ""
                    }`}
                  >
                    <div className="flex items-center justify-between gap-2">
                      <span data-testid="name" className="truncate font-semibold">
                        {i.client_name}
                      </span>
                      <span className="shrink-0 text-[11px] text-muted-foreground">
                        {timeOf(i.last.at)}
                      </span>
                    </div>
                    <p className="mt-0.5 truncate text-sm text-muted-foreground">
                      <span className="font-medium text-foreground">{eventLabel(i.last)}</span>
                      <span className="capitalize">
                        {" "}
                        · {i.last.channel === "voice" ? "call" : i.last.channel}:{" "}
                      </span>
                      {splitFiles(i.last.text).text || "(file)"}
                    </p>
                    <div className="mt-1 flex flex-wrap gap-1.5 text-[11px]">
                      {i.waiting_since ? (
                        <Tag tone="warning">Waiting {waited(i.waiting_since)}</Tag>
                      ) : null}
                      {i.open_escalations ? <Tag tone="destructive">Escalated</Tag> : null}
                      {i.drafts_waiting ? (
                        <Tag tone="primary">{i.drafts_waiting} AI draft</Tag>
                      ) : null}
                      {i.active_promise ? (
                        <Tag tone="success">Promise {i.active_promise.date}</Tag>
                      ) : null}
                      {i.holds ? <Tag tone="muted">On hold</Tag> : null}
                      {i.last_failed_send ? <Tag tone="warning">Send failed</Tag> : null}
                    </div>
                  </button>
                </li>
              ))}
            </ul>
          )}
        </div>
        {open ? (
          <div className="surface-card overflow-hidden">
            <div className="flex items-center justify-between border-b border-border px-4 py-2.5">
              <a
                href={`/clients/${encodeURIComponent(open.client_id)}`}
                className="font-semibold underline"
              >
                {open.client_name}
              </a>
              <button type="button" className="text-xs underline" onClick={() => setOpen(null)}>
                Close
              </button>
            </div>
            <ConversationView
              key={open.client_id}
              clientId={open.client_id}
              clientName={open.client_name}
            />
          </div>
        ) : null}
      </div>
    </AppShell>
  );
}

const TONES: Record<string, string> = {
  warning: "bg-warning/15 text-warning",
  destructive: "bg-destructive/12 text-destructive",
  primary: "bg-primary/10 text-primary",
  success: "bg-success/12 text-success",
  muted: "bg-muted text-muted-foreground",
};
function Tag({ tone, children }: { tone: string; children: React.ReactNode }) {
  return <span className={`rounded-full px-2 py-0.5 font-medium ${TONES[tone]}`}>{children}</span>;
}
