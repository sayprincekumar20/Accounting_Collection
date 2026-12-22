import { useState } from "react";
import { ChevronRight, RefreshCw } from "lucide-react";
import { peso } from "@/lib/collections";
import type { HomeData, HomePriority } from "./home-data";

// Home screen of the AI assistant ("Collections Intelligence Center"): greeting, live numbers, today's
// priorities and the open workflow problems. Data comes from /api/assistant/home (read-only).
const PAGE_FOR: Record<string, { to: string; label: string }> = {
  escalations: { to: "/escalations", label: "Review cases" },
  promises: { to: "/promises", label: "Open promises" },
  approvals: { to: "/approvals", label: "Open approvals" },
  none_approved: { to: "/approvals", label: "Open approvals" },
};

const BADGE: Record<HomePriority["tone"], string> = {
  danger: "bg-destructive/12 text-destructive",
  warning: "bg-warning/20 text-foreground",
  info: "bg-secondary text-secondary-foreground",
  ok: "bg-muted text-muted-foreground",
};

const greeting = () => {
  const h = (new Date().getUTCHours() + 8) % 24; // Manila
  return h < 12 ? "Good morning" : h < 18 ? "Good afternoon" : "Good evening";
};
const num = (v: number | null | undefined) => (v == null ? "—" : v.toLocaleString("en-PH"));
/** "9:44 AM", Manila time. */
const loadedAt = (iso: string | undefined) => {
  const d = iso ? new Date(iso) : null;
  if (!d || Number.isNaN(d.getTime())) return "";
  return new Intl.DateTimeFormat("en-US", {
    hour: "numeric",
    minute: "2-digit",
    timeZone: "Asia/Manila",
  }).format(d);
};

interface Props {
  data: HomeData | undefined;
  loading: boolean;
  failed: boolean;
  onAsk: (text: string) => void;
  onNavigate: (to: string) => void;
  /** Reload the numbers now. */
  onRefresh?: () => void;
}

export function AssistantHome({ data, loading, failed, onAsk, onNavigate, onRefresh }: Props) {
  const [showHealth, setShowHealth] = useState(false);
  const s = data?.stats;
  const urgent = data?.detail?.health?.urgent ?? 0;
  const issuesTone =
    (s?.workflow_issues ?? 0) === 0
      ? ""
      : urgent > 0
        ? "text-destructive"
        : "text-[color:var(--warning)]";

  const tiles: {
    key: string;
    value: number | null | undefined;
    label: string;
    /** One line under the label: of how many, how much. */
    sub: string;
    /** What the number counts, in plain words (hover). */
    explain: string;
    tone: string;
    onClick: () => void;
  }[] = [
    {
      key: "overdue",
      value: s?.overdue_all,
      label: "Overdue clients",
      sub: [
        s?.overdue_all_amount != null ? peso(s.overdue_all_amount) : "",
        s?.overdue_accounts != null ? `${num(s.overdue_accounts)} can be reminded` : "",
      ]
        .filter(Boolean)
        .join(" · "),
      explain:
        "Every client with an overdue amount, as on the Clients page. Can be reminded: Sales Team clients that are not internal accounts.",
      tone: "text-destructive",
      onClick: () => onNavigate("/clients"),
    },
    {
      key: "esc",
      value: s?.open_escalations,
      label: "Open escalations",
      sub: "raised by clients, not closed",
      explain:
        "Cases a client raised (dispute, payment claim, document request, callback) that are not done. System notifications are not counted.",
      tone: "",
      onClick: () => onNavigate("/escalations"),
    },
    {
      key: "prom",
      value: s?.promises_due,
      label: "Promises due",
      sub: s?.promises_owed ? `${peso(s.promises_owed)} still owed` : "due today or missed",
      explain:
        "Latest payment promise per client that is due today, or whose date passed while the client still owes.",
      tone: "",
      onClick: () => onNavigate("/promises"),
    },
    {
      key: "wf",
      value: s?.workflow_issues,
      label: "Workflow issues",
      sub: "open problems with sending",
      explain:
        "Open health alerts of the reminder engine (for example the SMS phone offline, a provider failing).",
      tone: issuesTone,
      onClick: () =>
        (s?.workflow_issues ?? 0) > 0
          ? setShowHealth((v) => !v)
          : onAsk("Check the workflows and tell me what needs attention and what to do."),
    },
  ];

  return (
    <div className="space-y-5">
      <div>
        <div className="flex items-start justify-between gap-3">
          <h2 className="text-xl font-semibold">{greeting()}, AR Team!</h2>
          {onRefresh || data?.generated_at ? (
            <div className="flex shrink-0 items-center gap-1.5 text-[11px] text-muted-foreground">
              {loadedAt(data?.generated_at) ? (
                <span>Updated {loadedAt(data?.generated_at)}</span>
              ) : null}
              {onRefresh ? (
                <button
                  type="button"
                  onClick={onRefresh}
                  aria-label="Refresh the numbers"
                  title="Refresh the numbers"
                  className="rounded p-1 hover:bg-muted"
                >
                  <RefreshCw className={`h-3.5 w-3.5 ${loading ? "animate-spin" : ""}`} />
                </button>
              ) : null}
            </div>
          ) : null}
        </div>
        <p className="mt-1 text-sm text-muted-foreground">
          I am monitoring your collections operation. Here is today&apos;s activity.
        </p>
        {failed ? (
          <p className="mt-2 text-xs text-destructive">
            Live numbers are unavailable right now. You can still ask me anything.
          </p>
        ) : null}
        {data?.errors?.length ? (
          <p className="mt-2 text-xs text-muted-foreground">
            Some numbers could not be loaded: {data.errors.join(", ")}.
          </p>
        ) : null}
      </div>

      <div className="grid grid-cols-2 gap-x-4 gap-y-5">
        {tiles.map((t) => (
          <button
            key={t.key}
            type="button"
            onClick={t.onClick}
            title={t.explain}
            className="rounded-lg p-1 text-left hover:bg-muted/60"
          >
            <p
              className={`text-3xl font-semibold tabular-nums ${t.tone} ${loading ? "opacity-40" : ""}`}
            >
              {num(t.value)}
            </p>
            <p className="mt-1 text-xs text-muted-foreground">{t.label}</p>
            {t.sub && t.value != null ? (
              <p className="text-[11px] text-muted-foreground/80">{t.sub}</p>
            ) : null}
            <span className="sr-only">{t.explain}</span>
          </button>
        ))}
      </div>

      {data?.brief ? <Brief brief={data.brief} onAsk={onAsk} /> : null}

      {showHealth && data?.health_events?.length ? (
        <div className="space-y-2 rounded-xl border border-border p-3">
          <p className="text-xs font-semibold uppercase tracking-wide text-muted-foreground">
            Open workflow problems
          </p>
          {data.health_events.map((e) => (
            <div key={e.event_key} className="text-sm">
              <p className="flex items-center gap-2 font-medium">
                <span
                  className={`inline-block h-2 w-2 rounded-full ${e.severity === "urgent" ? "bg-destructive" : "bg-warning"}`}
                />
                {e.title}
                <span className="text-[11px] font-normal text-muted-foreground">{e.severity}</span>
              </p>
              <p className="ml-4 text-xs text-muted-foreground">{e.detail}</p>
              {e.suggested_fix ? (
                <p className="ml-4 text-xs">
                  <span className="font-medium">What to do:</span> {e.suggested_fix}
                </p>
              ) : null}
            </div>
          ))}
        </div>
      ) : null}

      <div className="space-y-2">
        <p className="text-sm font-semibold">Today&apos;s priorities</p>
        {(data?.priorities ?? []).map((p) => {
          const page = PAGE_FOR[p.id];
          return (
            <div key={p.id} className="rounded-xl border border-border p-3">
              <button
                type="button"
                disabled={!p.prompt}
                onClick={() => p.prompt && onAsk(p.prompt)}
                className="block w-full text-left disabled:cursor-default"
              >
                <span className="flex items-start justify-between gap-2">
                  <span className="text-sm font-semibold">{p.title}</span>
                  <span
                    className={`shrink-0 rounded-full px-2 py-0.5 text-[11px] font-semibold ${BADGE[p.tone]}`}
                  >
                    {p.badge}
                  </span>
                </span>
                {p.detail ? (
                  <span className="mt-1 block text-xs text-muted-foreground">{p.detail}</span>
                ) : null}
              </button>
              {page ? (
                <div className="mt-2 flex justify-end">
                  <button
                    type="button"
                    onClick={() => onNavigate(page.to)}
                    className="inline-flex items-center text-xs font-medium text-destructive hover:underline"
                  >
                    {page.label}
                    <ChevronRight className="h-3 w-3" />
                  </button>
                </div>
              ) : null}
            </div>
          );
        })}
        {!data && loading ? <p className="text-xs text-muted-foreground">Loading…</p> : null}
      </div>

      <p className="border-t border-border pt-4 text-sm font-semibold">
        What would you like me to do?
      </p>
    </div>
  );
}

const STATUS_WORD: Record<string, string> = {
  PENDING: "ready",
  WAITING_SCHEDULE: "waiting",
  WAITING_QUOTA: "daily limit",
  SENT: "sent",
  DELIVERED: "delivered",
  LOCKED: "answered",
  CALLING: "calling",
  CALL_NOT_REACHED: "not reached",
  FAILED: "failed",
  SUPPRESSED: "paused",
};
const word = (st: string) => (st ? (STATUS_WORD[st] ?? st.toLowerCase()) : "—");

/** Today's brief: who is due today, Grace's calls not reached this week, new escalations (24h), replies to review. */
function Brief({
  brief,
  onAsk,
}: {
  brief: NonNullable<HomeData["brief"]>;
  onAsk: (t: string) => void;
}) {
  const section = (
    title: string,
    count: number | null,
    prompt: string,
    lines: { key: string; main: string; sub: string }[] | null,
  ) => (
    <div className="rounded-lg border border-border p-2.5">
      <button
        type="button"
        onClick={() => onAsk(prompt)}
        className="flex w-full items-center justify-between text-left text-xs font-semibold hover:underline"
      >
        <span>{title}</span>
        <span className="tabular-nums">{count == null ? "—" : count}</span>
      </button>
      {lines && lines.length ? (
        <ul className="mt-1 space-y-0.5">
          {lines.slice(0, 4).map((l) => (
            <li key={l.key} className="flex justify-between gap-2 text-[11px]">
              <span className="truncate">{l.main}</span>
              <span className="shrink-0 text-muted-foreground">{l.sub}</span>
            </li>
          ))}
          {lines.length > 4 ? (
            <li className="text-[11px] text-muted-foreground">and {lines.length - 4} more</li>
          ) : null}
        </ul>
      ) : null}
    </div>
  );
  return (
    <div className="space-y-2">
      <p className="text-sm font-semibold">Today&apos;s brief</p>
      <div className="grid grid-cols-1 gap-2">
        {section(
          "Due today",
          brief.due_today?.length ?? null,
          "Who is due for a text or a call today, and why that day?",
          brief.due_today?.map((c, i) => ({
            key: `d${i}`,
            main: c.client,
            sub: `text ${word(c.text)} · call ${word(c.call)}`,
          })) ?? null,
        )}
        {section(
          "Call not reached",
          brief.not_reached?.length ?? null,
          "Which clients could Grace not reach this week, and why?",
          brief.not_reached?.map((c, i) => ({
            key: `n${i}`,
            main: c.client,
            sub: `${c.attempts} tries`,
          })) ?? null,
        )}
        {section(
          "New escalations",
          brief.new_escalations?.length ?? null,
          "Show the escalations opened in the last 24 hours and what AR should do.",
          brief.new_escalations?.map((c, i) => ({ key: `e${i}`, main: c.client, sub: c.reason })) ??
            null,
        )}
        {section(
          "Replies to review",
          brief.drafts_waiting,
          "Show the reply drafts waiting for review.",
          null,
        )}
      </div>
    </div>
  );
}
