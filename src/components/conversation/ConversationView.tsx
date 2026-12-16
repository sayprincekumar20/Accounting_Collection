import { useEffect, useRef, useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { ReplyComposer } from "@/components/collections/ReplyComposer";
import { getHandlerName } from "@/lib/handler-name";
import { plural, splitQuoted } from "@/lib/inbox-format";
import {
  eventLabel,
  groupByDay,
  replyChannel,
  splitFiles,
  statusLabel,
  timeOf,
  type Conversation,
  type ConvEvent,
} from "@/lib/conversation";

// One client's whole conversation: reminders, client messages, AI answers and drafts, AR replies, Grace's calls,
// promises and escalations, from the backend's record of this client's company. AR answers at the bottom.

const CHANNELS = [
  ["", "All"],
  ["email", "Email"],
  ["sms", "SMS"],
  ["viber", "Viber"],
  ["whatsapp", "WhatsApp"],
  ["voice", "Calls"],
] as const;

const KINDS = [
  ["", "All"],
  ["messages", "Messages"],
  ["calls", "Calls"],
  ["promises", "Promises"],
  ["escalations", "Escalations"],
] as const;
function kindOf(e: ConvEvent): string {
  if (e.kind === "promise") return "promises";
  if (e.kind === "escalation") return "escalations";
  if (e.channel === "voice" || e.kind === "call" || e.kind === "followup" || e.kind === "alert")
    return "calls";
  return "messages";
}

const TONE: Record<string, string> = {
  reminder: "border-border bg-card text-foreground",
  client: "border-border bg-muted text-foreground",
  ai: "border-ai-strong/15 bg-ai-soft text-foreground",
  ai_draft: "border-dashed border-ai-strong/50 bg-background text-foreground",
  ar: "border-transparent bg-primary text-primary-foreground",
  call: "border-border bg-muted text-foreground",
};
const LABEL: Record<string, string> = {
  email: "Email",
  sms: "SMS",
  viber: "Viber",
  whatsapp: "WhatsApp",
};
const BAD = new Set(["failed", "broken", "open", "in_progress", "waiting", "not_reached"]);

const ago = (iso: string) => {
  const h = Math.max(0, Math.round((Date.now() - new Date(iso).getTime()) / 3_600_000));
  return h < 1 ? "under an hour" : h < 48 ? `${h} h` : `${Math.round(h / 24)} days`;
};

export function ConversationView({
  clientId,
  clientName,
  phone,
  email,
  pane = false,
  tabs = "channel",
  maxBodyHeight,
  onlyChannel = "",
}: {
  clientId: string;
  clientName?: string;
  phone?: string;
  email?: string;
  /** Shown as the inbox's right pane: fills its height, messages scroll on their own (opening at the newest), the
   * reply box stays at the bottom, and there is no channel filter (the inbox list has the one channel filter). */
  pane?: boolean;
  /** Filter chips by channel (default) or by kind: All, Messages, Calls, Promises, Escalations (client page). */
  tabs?: "channel" | "kind";
  /** Let the messages scroll inside this height, newest in view (client page). */
  maxBodyHeight?: string;
  /** Opened from a channel tab (SMS, Viber, WhatsApp, Email): show that channel's messages like a chat, and reply on
   * that channel only. "Show everything" brings the full history back (Prince, 16 Dec 2026). */
  onlyChannel?: string;
}) {
  const qc = useQueryClient();
  const [channel, setChannel] = useState(onlyChannel);
  const [showHeld, setShowHeld] = useState(false);
  const [draft, setDraft] = useState<{ id: number; text: string; channel: string } | null>(null);
  const key = ["client-conversation", clientId];
  const { data, isLoading, error } = useQuery({
    queryKey: key,
    queryFn: async () => {
      const r = await fetch(`/api/client-conversation?client_id=${encodeURIComponent(clientId)}`);
      if (!r.ok) throw new Error("The conversation could not be loaded.");
      return (await r.json()) as Conversation;
    },
  });

  // Opened from the Messages inbox the contact is not known yet: take it from the client snapshot.
  const contact = useQuery({
    queryKey: ["client-snapshot-contact", clientId],
    enabled: phone === undefined && email === undefined,
    queryFn: async () => {
      const r = await fetch(`/api/client-snapshot?client_id=${encodeURIComponent(clientId)}`);
      if (!r.ok) return { phone: "", email: "" };
      const j = (await r.json()) as { phone?: string; email?: string };
      return { phone: j.phone ?? "", email: j.email ?? "" };
    },
  });
  const toPhone = phone ?? contact.data?.phone ?? "";
  const toEmail = email ?? contact.data?.email ?? "";

  // Open at the newest message.
  const scroller = useRef<HTMLDivElement>(null);
  const count = data?.events.length ?? 0;
  useEffect(() => {
    const el = scroller.current;
    if (el && typeof el.scrollTo === "function") el.scrollTo({ top: el.scrollHeight });
  }, [count, channel]);

  if (isLoading)
    return <p className="p-4 text-sm text-muted-foreground">Loading the conversation…</p>;
  if (error || !data)
    return <p className="p-4 text-sm text-destructive">The conversation could not be loaded.</p>;

  const inChannel = data.events.filter((e) =>
    tabs === "kind" ? !channel || kindOf(e) === channel : !channel || e.channel === channel,
  );
  // AI drafts the agent was told not to send (AR has the case) are hidden unless asked for; repeats are shown once.
  const held = inChannel.filter((e) => e.kind === "ai_draft" && e.status === "held");
  const seenText = new Set<string>();
  const events = inChannel.filter((e) => {
    if (e.kind !== "ai_draft" || e.status !== "held") return true;
    if (!showHeld) return false;
    const k = e.text.trim();
    if (seenText.has(k)) return false;
    seenText.add(k);
    return true;
  });
  const others = onlyChannel ? data.events.length - inChannel.length : 0;
  const now = data.now;
  const facts = [
    now.waiting_since ? `Client waiting for an answer for ${ago(now.waiting_since)}` : "",
    now.open_escalations ? plural(now.open_escalations, "open escalation") : "",
    now.active_promise ? `Promised to pay by ${now.active_promise.date}` : "",
    now.holds ? `${plural(now.holds, "promise")} on hold while we verify` : "",
    now.drafts_waiting ? `${plural(now.drafts_waiting, "AI draft")} to review` : "",
    now.last_failed_send ? `Last send failed ${ago(now.last_failed_send)} ago` : "",
  ].filter(Boolean);

  const dismiss = async (id: number) => {
    await fetch("/api/client-conversation", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ draft_id: id, action: "dismiss", by: getHandlerName() }),
    });
    await qc.invalidateQueries({ queryKey: key });
  };
  // Reply on the latest email thread with its subject ("Re: ..."), so Reply all and Forward work too.
  const lastEmail = [...data.events]
    .reverse()
    .find((e) => e.channel === "email" && e.detail["thread_id"]);
  const lastSubject = String(
    [...data.events].reverse().find((e) => e.channel === "email" && e.detail["subject"])?.detail[
      "subject"
    ] ?? "",
  );
  const replySubject = lastSubject
    ? `Re: ${lastSubject.replace(/^(?:(?:re|fwd?):\s*)+/i, "")}`
    : "";
  const composerChannel = onlyChannel
    ? replyChannel(data.events, onlyChannel)
    : draft
      ? replyChannel(data.events, draft.channel)
      : replyChannel(data.events, channel);
  // WhatsApp: free text only within 24 hours of the client's last WhatsApp message; otherwise the approved template.
  const lastWhatsAppFromClient = [...data.events]
    .reverse()
    .find((e) => e.channel === "whatsapp" && e.author === "client")?.at;

  return (
    <div className={pane ? "flex h-full flex-col" : "flex flex-col"}>
      <div className="shrink-0 border-b border-border px-4 py-2.5 text-sm">
        <span className="font-semibold">Now: </span>
        {facts.length ? facts.join(" · ") : "Nothing waiting on us."}
      </div>
      <div
        role="tablist"
        aria-label={tabs === "kind" ? "Show" : "Channel"}
        className={pane ? "hidden" : "flex flex-wrap gap-1.5 border-b border-border px-4 py-2"}
      >
        {(tabs === "kind" ? KINDS : CHANNELS).map(([id, label]) => (
          <button
            key={id}
            type="button"
            role="tab"
            aria-selected={channel === id}
            onClick={() => setChannel(id)}
            className={`rounded-full px-3 py-1 text-xs font-semibold ${
              channel === id
                ? "bg-primary text-primary-foreground"
                : "bg-muted text-muted-foreground"
            }`}
          >
            {label}
          </button>
        ))}
      </div>
      <div
        ref={scroller}
        style={maxBodyHeight ? { maxHeight: maxBodyHeight } : undefined}
        className={pane ? "min-h-0 flex-1 overflow-y-auto" : maxBodyHeight ? "overflow-y-auto" : ""}
      >
        {onlyChannel || held.length ? (
          <div className="flex flex-wrap items-center justify-center gap-x-3 gap-y-1 border-b border-border px-4 py-1.5 text-[11px] text-muted-foreground">
            {onlyChannel ? (
              channel ? (
                <span>
                  Showing {LABEL[onlyChannel] ?? onlyChannel} only
                  {others ? ` · ${plural(others, "item")} on other channels` : ""} ·{" "}
                  <button
                    type="button"
                    className="font-semibold underline"
                    onClick={() => setChannel("")}
                  >
                    Show everything
                  </button>
                </span>
              ) : (
                <button
                  type="button"
                  className="font-semibold underline"
                  onClick={() => setChannel(onlyChannel)}
                >
                  Show {LABEL[onlyChannel] ?? onlyChannel} only
                </button>
              )
            ) : null}
            {held.length ? (
              <button type="button" className="underline" onClick={() => setShowHeld(!showHeld)}>
                {showHeld ? "Hide" : "Show"} {plural(held.length, "held-back AI draft")}
              </button>
            ) : null}
          </div>
        ) : null}
        <ol className="space-y-5 p-4">
          {events.length === 0 ? (
            <li className="text-sm text-muted-foreground">Nothing here yet.</li>
          ) : null}
          {groupByDay(events).map((g) => (
            <li key={g.day}>
              <p className="mb-2 text-center text-[11px] font-semibold uppercase tracking-wider text-muted-foreground">
                {g.day}
              </p>
              <ul className="space-y-3">
                {g.events.map((e) =>
                  e.kind === "followup" ? (
                    <FollowUp
                      key={e.ref}
                      e={e}
                      clientId={clientId}
                      active={now.call_followup?.queue_id === e.detail["queue_id"]}
                      phone={toPhone}
                      onChanged={() => void qc.invalidateQueries()}
                    />
                  ) : (
                    <Entry
                      key={e.ref}
                      e={e}
                      onUse={(id, text) => setDraft({ id, text, channel: e.channel })}
                      onDismiss={dismiss}
                    />
                  ),
                )}
              </ul>
            </li>
          ))}
        </ol>
      </div>
      <div
        className={
          pane
            ? "max-h-[60%] shrink-0 overflow-y-auto border-t border-border p-3"
            : "border-t border-border p-4"
        }
      >
        <ReplyComposer
          key={`${draft ? `draft-${draft.id}` : composerChannel}-${toEmail}`}
          channel={composerChannel}
          draftKey={draft ? `conv-draft-${draft.id}` : `conv-${clientId}`}
          clientId={clientId}
          {...(composerChannel === "whatsapp"
            ? { lastClientMessageAt: lastWhatsAppFromClient, templateClientId: clientId }
            : {})}
          draftId={draft?.id}
          prefill={draft?.text}
          clientName={clientName ?? ""}
          email={toEmail}
          phone={toPhone}
          {...(lastEmail ? { threadId: String(lastEmail.detail["thread_id"]) } : {})}
          {...(replySubject ? { subject: replySubject } : {})}
          onSent={() => {
            setDraft(null);
            void qc.invalidateQueries({ queryKey: key });
          }}
        />
      </div>
    </div>
  );
}

function Entry({
  e,
  onUse,
  onDismiss,
}: {
  e: ConvEvent;
  onUse: (id: number, text: string) => void;
  onDismiss: (id: number) => void;
}) {
  const status = statusLabel(e.status);
  const statusTag = status ? (
    <span className={BAD.has(e.status) ? "font-semibold text-warning-strong" : ""}>{status}</span>
  ) : null;
  const head = (
    <div className="flex flex-wrap items-center gap-1.5 text-[11px] text-muted-foreground">
      <span className="font-semibold text-foreground">{eventLabel(e)}</span>
      <span className="capitalize">{e.channel === "voice" ? "call" : e.channel}</span>
      <span>{timeOf(e.at)}</span>
      {statusTag}
      {e.detail["statement_version"] ? (
        <span>SOA v{String(e.detail["statement_version"])}</span>
      ) : null}
    </div>
  );

  if (e.kind === "alert")
    return (
      <li className="mx-auto max-w-[90%] rounded-lg border border-dashed border-border px-3 py-2 text-center text-xs text-muted-foreground">
        <span className="font-semibold text-foreground">{eventLabel(e)}</span> · {timeOf(e.at)}
        <p className="mt-0.5">{e.text}</p>
      </li>
    );
  if (e.kind === "promise" || e.kind === "escalation") {
    const note = String(e.detail["ar_note"] ?? "");
    return (
      <li className="mx-auto max-w-[90%] rounded-lg border border-border bg-card px-3 py-2 text-center text-xs">
        {head}
        <p className="mt-0.5">
          {e.kind === "escalation" && e.ref ? `${e.ref}: ` : ""}
          {e.text}
        </p>
        {note ? <p className="mt-0.5 text-muted-foreground">AR note: {note}</p> : null}
        {e.kind === "promise" &&
        (e.status === "open" || e.status === "hold") &&
        /^p\d+$/.test(e.ref) ? (
          <CancelPromise id={Number(e.ref.slice(1))} />
        ) : null}
      </li>
    );
  }

  const outbound = e.kind !== "client" && e.kind !== "call";
  const { text: whole, files } = splitFiles(e.text);
  const { body, quoted } = e.channel === "email" ? splitQuoted(whole) : { body: whole, quoted: "" };
  const text = body || (quoted ? "" : whole);
  const draftId = Number(e.detail["draft_id"]) || 0;
  return (
    <li className={`flex flex-col gap-1 ${outbound ? "items-end" : "items-start"}`}>
      {head}
      {text ? (
        <div
          data-bubble
          className={`max-w-[85%] whitespace-pre-wrap rounded-xl border px-3.5 py-2.5 text-sm ${TONE[e.kind] ?? TONE["client"]}`}
        >
          {e.channel === "voice" && text.length > 220 ? <Transcript text={text} /> : text}
          {quoted ? <Quoted text={quoted} /> : null}
        </div>
      ) : quoted ? (
        <div
          data-bubble
          className="max-w-[85%] rounded-xl border border-border px-3.5 py-2 text-sm"
        >
          <Quoted text={quoted} />
        </div>
      ) : null}
      {files.length ? (
        <div className="flex flex-wrap gap-1">
          {files.map((f) => (
            <span
              key={f}
              className="rounded-md border border-border bg-card px-2 py-0.5 text-[11px]"
            >
              {f}
            </span>
          ))}
        </div>
      ) : null}
      {e.status === "failed" && e.detail["error"] ? (
        <p className="text-[11px] text-destructive">{String(e.detail["error"])}</p>
      ) : null}
      {e.kind === "ai_draft" && e.status === "waiting" && draftId ? (
        <div className="flex gap-2 text-xs">
          <button
            type="button"
            className="rounded-md bg-primary px-2.5 py-1 font-medium text-primary-foreground"
            onClick={() => onUse(draftId, whole)}
          >
            Use as reply
          </button>
          <button
            type="button"
            className="rounded-md border border-input px-2.5 py-1 font-medium"
            onClick={() => onDismiss(draftId)}
          >
            Dismiss
          </button>
        </div>
      ) : null}
    </li>
  );
}

/** A call transcript: its first lines, the rest on request (calls were long walls of text). */
function Transcript({ text }: { text: string }) {
  const [open, setOpen] = useState(false);
  const lines = text.split("\n");
  const end = lines.find((l) => l.startsWith("[Call ended")) ?? "";
  return (
    <>
      {open ? text : `${lines.slice(0, 2).join("\n")}\n…${end ? `\n${end}` : ""}`}
      <button
        type="button"
        aria-expanded={open}
        onClick={() => setOpen(!open)}
        className="mt-1 block text-xs font-semibold underline opacity-80"
      >
        {open ? "Hide transcript" : `Show full transcript (${lines.length} lines)`}
      </button>
    </>
  );
}

function Quoted({ text }: { text: string }) {
  const [open, setOpen] = useState(false);
  return (
    <div className="mt-1.5">
      <button
        type="button"
        aria-expanded={open}
        onClick={() => setOpen(!open)}
        className="text-xs font-semibold underline opacity-80"
      >
        {open ? "Hide quoted text" : "Show quoted text"}
      </button>
      {open ? <p className="mt-1 whitespace-pre-wrap text-xs opacity-75">{text}</p> : null}
    </div>
  );
}

const OUTCOMES = [
  ["talked", "Talked to the client"],
  ["no_answer", "No answer"],
  ["promised", "Promised to pay"],
] as const;

/** Grace's call and its retry went unanswered: a friendly note for AR, never an escalation. */
function FollowUp({
  e,
  clientId,
  active,
  phone,
  onChanged,
}: {
  e: ConvEvent;
  clientId: string;
  active: boolean;
  phone: string;
  onChanged: () => void;
}) {
  const [history, setHistory] = useState(false);
  const [logging, setLogging] = useState(false);
  const [outcome, setOutcome] = useState<(typeof OUTCOMES)[number][0]>("talked");
  const [date, setDate] = useState("");
  const [note, setNote] = useState("");
  const [msg, setMsg] = useState("");
  const [busy, setBusy] = useState(false);
  const attempts = (e.detail["attempts"] as { at: string; outcome: string; why: string }[]) ?? [];
  const number = String(e.detail["contact_number"] || phone || "");

  const post = async (url: string, body: Record<string, unknown>, ok: string) => {
    setBusy(true);
    setMsg("");
    try {
      const r = await fetch(url, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(body),
      });
      const j = (await r.json().catch(() => ({}))) as { error?: string; detail?: string };
      if (!r.ok) throw new Error(j.error || j.detail || "That did not work");
      setMsg(ok);
      onChanged();
      return true;
    } catch (err) {
      setMsg(err instanceof Error ? err.message : "That did not work");
      return false;
    } finally {
      setBusy(false);
    }
  };

  return (
    <li className="mx-auto w-full max-w-[90%] rounded-xl border border-border bg-card px-4 py-3 text-sm">
      <div className="flex flex-wrap items-center gap-1.5 text-[11px] text-muted-foreground">
        <span className="font-semibold text-foreground">Call follow-up</span>
        <span>{timeOf(e.at)}</span>
        {!active ? <span>· followed up</span> : null}
      </div>
      <p className="mt-1">{e.text}</p>
      <div className="mt-2 flex flex-wrap gap-2 text-xs">
        {active && number ? (
          <a
            href={`tel:${number.replace(/[^\d+]/g, "")}`}
            className="rounded-md bg-primary px-2.5 py-1 font-semibold text-primary-foreground"
          >
            Call manually
          </a>
        ) : null}
        {active ? (
          <>
            <button
              type="button"
              onClick={() => setLogging(!logging)}
              className="rounded-md border border-input px-2.5 py-1 font-semibold"
            >
              Log a manual call
            </button>
            <button
              type="button"
              disabled={busy}
              onClick={() =>
                void post(
                  "/api/engine",
                  { action: "call-again", id: Number(e.detail["queue_id"]), who: getHandlerName() },
                  "Grace will call again.",
                )
              }
              className="rounded-md border border-input px-2.5 py-1 font-semibold disabled:opacity-50"
            >
              Ask Grace to call again
            </button>
          </>
        ) : null}
        <button
          type="button"
          aria-expanded={history}
          onClick={() => setHistory(!history)}
          className="rounded-md border border-input px-2.5 py-1 font-semibold"
        >
          Call history
        </button>
      </div>
      {history ? (
        <ol className="mt-2 space-y-0.5 text-xs text-muted-foreground">
          {attempts.map((a, k) => (
            <li key={a.at}>
              Call {k + 1}:{" "}
              {new Date(a.at).toLocaleString("en-PH", {
                timeZone: "Asia/Manila",
                dateStyle: "medium",
                timeStyle: "short",
              })}
              {" · "}
              {a.why ? a.why.replace(/-/g, " ") : "no answer"}
            </li>
          ))}
        </ol>
      ) : null}
      {logging ? (
        <form
          className="mt-3 space-y-2 rounded-lg border border-border p-3 text-xs"
          onSubmit={async (ev) => {
            ev.preventDefault();
            const ok = await post(
              "/api/client-conversation",
              {
                action: "manual-call",
                client_id: clientId,
                outcome,
                ...(outcome === "promised" ? { promise_date: date } : {}),
                note: note.trim(),
                by: getHandlerName(),
              },
              "Call saved.",
            );
            if (ok) setLogging(false);
          }}
        >
          <div role="radiogroup" aria-label="How did the call go?" className="flex flex-wrap gap-3">
            {OUTCOMES.map(([id, label]) => (
              <label key={id} className="flex items-center gap-1">
                <input
                  type="radio"
                  name={`outcome-${e.ref}`}
                  checked={outcome === id}
                  onChange={() => setOutcome(id)}
                />
                {label}
              </label>
            ))}
          </div>
          {outcome === "promised" ? (
            <label className="block">
              Promised date
              <input
                type="date"
                required
                value={date}
                onChange={(x) => setDate(x.target.value)}
                className="ml-2 rounded border border-input px-1.5 py-0.5"
              />
            </label>
          ) : null}
          <label className="block">
            Note
            <textarea
              value={note}
              onChange={(x) => setNote(x.target.value)}
              maxLength={1000}
              rows={2}
              className="mt-1 block w-full rounded border border-input px-2 py-1"
            />
          </label>
          <button
            type="submit"
            disabled={busy || (outcome === "promised" && !date)}
            className="rounded-md bg-primary px-3 py-1 font-semibold text-primary-foreground disabled:opacity-50"
          >
            Save call
          </button>
        </form>
      ) : null}
      {msg ? <p className="mt-2 text-xs text-muted-foreground">{msg}</p> : null}
    </li>
  );
}

/** "Cancel promise": for a wrong or test promise. It stays in the history as cancelled and stops pausing reminders. */
function CancelPromise({ id }: { id: number }) {
  const qc = useQueryClient();
  const [ask, setAsk] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  async function cancel() {
    const who = getHandlerName();
    if (!who) return;
    setBusy(true);
    setError("");
    try {
      const r = await fetch("/api/promise-cancel", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ id, cancelled_by: who }),
      });
      const j = (await r.json().catch(() => ({}))) as { error?: string };
      if (!r.ok) throw new Error(j.error || `Failed (${r.status})`);
      void qc.invalidateQueries();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed");
    } finally {
      setBusy(false);
      setAsk(false);
    }
  }
  return (
    <div className="mt-1 flex items-center justify-center gap-2">
      {ask ? (
        <>
          <span>Cancel this promise? Reminders start again.</span>
          <button
            type="button"
            disabled={busy}
            onClick={() => void cancel()}
            className="rounded border border-destructive px-2 py-0.5 font-semibold text-destructive hover:bg-destructive/10"
          >
            Yes, cancel it
          </button>
          <button type="button" onClick={() => setAsk(false)} className="underline">
            Keep it
          </button>
        </>
      ) : (
        <button type="button" onClick={() => setAsk(true)} className="underline">
          Cancel promise
        </button>
      )}
      {error ? <span className="text-destructive">{error}</span> : null}
    </div>
  );
}
