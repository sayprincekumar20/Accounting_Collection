import { ClientInvoices } from "@/components/collections/ClientInvoices";
import { ConversationView } from "@/components/conversation/ConversationView";
import { useEffect, useState } from "react";
import { escalationAgeHours, escalationType } from "@/lib/escalation-type";
import { createFileRoute, redirect } from "@tanstack/react-router";
import { SkeletonRows } from "@/components/collections/Skeleton";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Panel, StatCard, RefreshButton } from "@/components/collections/Bits";
import { RefTag } from "@/components/collections/LogCells";
import { downloadCsv } from "@/lib/csv";
import { IssueTools } from "@/components/collections/IssueTools";
import { Pager } from "@/components/collections/Pager";
import { usePaged } from "@/lib/use-paged";

export const Route = createFileRoute("/worklist")({
  // Moved: this content now lives on another page (kept as a redirect so old links keep working).
  beforeLoad: () => {
    throw redirect({
      href:
        "/escalations?tab=worklist" +
        (typeof window !== "undefined" && new URLSearchParams(window.location.search).get("q")
          ? "&q=" + encodeURIComponent(new URLSearchParams(window.location.search).get("q") || "")
          : ""),
    });
  },
});

interface Item {
  type?: string;
  automatic?: boolean;
  message?: string;
  entry_id: string;
  client_id: string;
  client_name: string;
  contact_person: string;
  email: string;
  phone: string;
  ar_owner: string;
  sales_person: string;
  balance: number;
  channel: string;
  reason: string;
  ref: string;
  recorded_at: string;
  status: "OPEN" | "IN_PROGRESS" | "WAITING_FOR_CUSTOMER" | "DONE";
  resolved_by?: string;
  handled_by: string;
  handled_at: string;
  ar_note: string;
}

const peso = (v: number) =>
  "PHP " +
  Number(v || 0).toLocaleString("en-PH", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
const when = (v: string) =>
  v
    ? new Date(v).toLocaleString("en-PH", {
        month: "short",
        day: "numeric",
        hour: "numeric",
        minute: "2-digit",
      })
    : "";
const STATUS_LABEL: Record<string, string> = {
  OPEN: "Open",
  IN_PROGRESS: "In progress",
  WAITING_FOR_CUSTOMER: "Waiting for customer",
  DONE: "Resolved",
};
const STATUS_TONE: Record<string, string> = {
  OPEN: "bg-danger-soft text-danger-strong",
  IN_PROGRESS: "bg-warning-soft text-warning-strong",
  WAITING_FOR_CUSTOMER: "bg-muted text-foreground",
  DONE: "bg-success/12 text-success",
};

export function WorklistContent() {
  const qc = useQueryClient();
  const { data, isLoading, isFetching, error, refetch } = useQuery({
    queryKey: ["worklist"],
    queryFn: async () => {
      const r = await fetch("/api/worklist");
      if (!r.ok) throw new Error("Worklist fetch failed");
      return ((await r.json()).items ?? []) as Item[];
    },
    refetchInterval: 300000,
    refetchOnWindowFocus: true,
  });
  const items = data ?? [];
  // Opened from an 'Escalated' badge: /worklist?q=<Ref> pre-fills the search and shows every status.
  const linkQ =
    typeof window !== "undefined" ? new URLSearchParams(window.location.search).get("q") || "" : "";
  // Default: every case not yet resolved. Resolved cases stay in history under "Resolved".
  const [status, setStatus] = useState<"ALL" | "ACTIVE" | Item["status"]>(linkQ ? "ALL" : "ACTIVE");
  const [openDetail, setOpenDetail] = useState<string | null>(null);
  const [q, setQ] = useState(linkQ);
  const [channel, setChannel] = useState("ALL");
  const [name, setName] = useState("");
  const [busy, setBusy] = useState<string | null>(null);
  const [err, setErr] = useState("");
  useEffect(() => {
    try {
      setName(sessionStorage.getItem("rgf-handler-name") || "");
    } catch {
      // ignore
    }
  }, []);
  const saveName = (v: string) => {
    setName(v);
    try {
      sessionStorage.setItem("rgf-handler-name", v);
    } catch {
      // ignore
    }
  };

  const count = (st: Item["status"]) => items.filter((i) => i.status === st).length;
  const visible = items.filter(
    (i) =>
      (status === "ALL" || (status === "ACTIVE" ? i.status !== "DONE" : i.status === status)) &&
      // "Voice" includes callback requests (channel VOICE_CALLBACK)
      (channel === "ALL" ||
        i.channel === channel ||
        (channel === "VOICE" && i.channel === "VOICE_CALLBACK")) &&
      (!q ||
        `${i.client_name} ${i.contact_person} ${i.reason} ${i.ref} ${i.ar_owner} ${i.handled_by}`
          .toLowerCase()
          .includes(q.toLowerCase())),
  );

  async function update(item: Item, next: Item["status"]) {
    setErr("");
    let who = name.trim();
    if (!who) {
      // Ask once; remembered for this browser session.
      const entered = window.prompt("Your name (shown as 'handled by'):", "");
      if (entered === null || !entered.trim()) return;
      who = entered.trim();
      saveName(who);
    }
    let note = item.ar_note;
    if (next === "DONE") {
      const n = window.prompt(
        "What was done? (optional note, e.g. 'Sent invoice copy 70467 by email')",
        item.ar_note || "",
      );
      if (n === null) return;
      note = n;
    }
    setBusy(item.entry_id);
    try {
      const r = await fetch("/api/worklist", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          entry_id: item.entry_id,
          status: next,
          handled_by: name.trim(),
          note,
          issue_kind: "ESCALATION",
          ref: item.ref,
        }),
      });
      if (!r.ok) {
        const b = (await r.json().catch(() => ({}))) as { detail?: string; error?: string };
        throw new Error(b.detail || b.error || "Update failed");
      }
      // Every page that shows escalations (badge, Overview, Clients, Messages, channel pages) refreshes now.
      await qc.invalidateQueries();
    } catch (e) {
      setErr(e instanceof Error ? e.message : "Update failed");
    } finally {
      setBusy(null);
    }
  }

  const { paged, pager } = usePaged(visible);
  const select =
    "h-9 rounded-lg border border-border bg-background px-2.5 text-sm focus:outline-none focus:ring-2 focus:ring-primary/40";
  return (
    <>
      <div className="mb-4 flex justify-end">
        <RefreshButton isFetching={isFetching} onRefresh={() => refetch()} />
      </div>
      <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
        {(["OPEN", "IN_PROGRESS", "WAITING_FOR_CUSTOMER", "DONE"] as const).map((st) => (
          <StatCard
            key={st}
            label={STATUS_LABEL[st] ?? st}
            value={String(count(st))}
            tone={st === "OPEN" ? "primary" : "default"}
            onClick={() => setStatus(status === st ? "ALL" : st)}
            active={status === st}
          />
        ))}
      </div>

      <div className="surface-card mt-5 flex flex-wrap items-center gap-2.5 p-3">
        <input
          value={q}
          onChange={(e) => setQ(e.target.value)}
          placeholder="Search client, reason, Ref, AR owner…"
          className={`${select} min-w-[220px] flex-1`}
        />
        <select
          value={status}
          onChange={(e) => setStatus(e.target.value as typeof status)}
          className={select}
          aria-label="Status"
        >
          <option value="ACTIVE">All unresolved</option>
          <option value="OPEN">Open</option>
          <option value="IN_PROGRESS">In progress</option>
          <option value="WAITING_FOR_CUSTOMER">Waiting for customer</option>
          <option value="DONE">Resolved</option>
          <option value="ALL">All, including resolved</option>
        </select>
        <select
          value={channel}
          onChange={(e) => setChannel(e.target.value)}
          className={select}
          aria-label="Channel"
        >
          <option value="ALL">All channels</option>
          <option value="EMAIL">Email</option>
          <option value="SMS">SMS</option>
          <option value="WHATSAPP">WhatsApp</option>
          <option value="VIBER">Viber</option>
          <option value="VOICE">Voice</option>
        </select>
        <input
          value={name}
          onChange={(e) => saveName(e.target.value)}
          placeholder="Your name (for 'handled by')"
          className={`${select} w-56`}
          aria-label="Your name"
        />
        <button
          type="button"
          onClick={() =>
            downloadCsv(
              "ar-worklist",
              [
                "Escalated at",
                "Client",
                "Contact",
                "Phone",
                "Email",
                "AR owner",
                "Sales person",
                "Balance",
                "Channel",
                "Reason",
                "Ref",
                "Status",
                "Handled by",
                "Handled at",
                "AR note",
              ],
              visible.map((i) => [
                i.recorded_at,
                i.client_name,
                i.contact_person,
                i.phone,
                i.email,
                i.ar_owner,
                i.sales_person,
                i.balance,
                i.channel,
                i.reason,
                i.ref,
                STATUS_LABEL[i.status],
                i.handled_by,
                i.handled_at,
                i.ar_note,
              ]),
            )
          }
          className="h-9 rounded-lg border border-border px-3 text-sm font-semibold hover:bg-muted"
        >
          Export CSV
        </button>
      </div>
      {err ? <p className="mt-2 text-sm text-destructive">{err}</p> : null}

      <div className="mt-5">
        <Panel title="Escalations" description={`${visible.length} shown · newest first`}>
          {isLoading ? <SkeletonRows /> : null}
          {error ? (
            <p className="px-4 py-6 text-sm text-destructive">Could not load the worklist.</p>
          ) : null}
          <ul className="divide-y divide-border">
            {paged.map((i) => (
              <li key={i.entry_id} className="grid gap-3 px-4 py-3 lg:grid-cols-[1.2fr_2fr_1fr]">
                <div className="min-w-0">
                  <p className="truncate text-sm font-semibold">{i.client_name}</p>
                  <p className="text-xs text-muted-foreground">
                    {[i.contact_person, i.phone, i.email].filter(Boolean).join(" · ")}
                  </p>
                  <p className="text-xs text-muted-foreground">
                    {peso(i.balance)} {i.ar_owner ? `· AR ${i.ar_owner}` : ""}
                  </p>
                </div>
                <div className="min-w-0">
                  <p className="text-[11px] font-semibold uppercase tracking-wide text-muted-foreground">
                    {i.channel} · {when(i.recorded_at)}
                  </p>
                  <div className="mt-1 flex flex-wrap items-center gap-1.5 text-[11px]">
                    <span className="rounded-full bg-secondary px-2 py-0.5 font-semibold text-secondary-foreground">
                      {i.type || escalationType(i.reason)}
                    </span>
                    {(() => {
                      const h = escalationAgeHours(i.recorded_at, i.status, i.handled_at);
                      const late =
                        i.status !== "DONE" && i.status !== "WAITING_FOR_CUSTOMER" && h >= 48;
                      const txt =
                        h < 48 ? `${Math.max(1, Math.round(h))} h` : `${Math.round(h / 24)} days`;
                      return (
                        <span
                          className={
                            late ? "font-semibold text-destructive" : "text-muted-foreground"
                          }
                        >
                          {i.status === "DONE" ? `handled in ${txt}` : `open ${txt}`}
                        </span>
                      );
                    })()}
                  </div>
                  <p className="mt-0.5 whitespace-pre-line text-sm">{i.reason}</p>
                  {i.message && i.message !== i.reason ? (
                    <details className="mt-1">
                      <summary className="cursor-pointer text-xs font-semibold text-primary">
                        What the client said / full details
                      </summary>
                      <pre className="mt-1 max-h-56 overflow-auto whitespace-pre-wrap rounded-lg bg-muted p-2 text-xs">
                        {i.message}
                      </pre>
                    </details>
                  ) : null}
                  <RefTag refId={i.ref} className="mt-1" />
                  {i.ar_note ? (
                    <p className="mt-1 text-xs text-muted-foreground">AR note: {i.ar_note}</p>
                  ) : null}
                  <IssueTools issueId={i.entry_id} issueRef={i.ref} kind="ESCALATION" />
                  <button
                    type="button"
                    aria-expanded={openDetail === i.entry_id}
                    onClick={() => setOpenDetail(openDetail === i.entry_id ? null : i.entry_id)}
                    className="mt-1 text-xs font-semibold text-primary underline"
                  >
                    {openDetail === i.entry_id
                      ? "Hide conversation and invoices"
                      : "Conversation and invoices"}
                  </button>
                </div>
                <div className="flex flex-col items-start gap-1.5">
                  <span
                    className={`rounded-full px-2.5 py-0.5 text-[11px] font-semibold ${STATUS_TONE[i.status]}`}
                  >
                    {STATUS_LABEL[i.status]}
                  </span>
                  {i.status === "DONE" && (i.resolved_by || i.handled_by) ? (
                    <span className="text-[11px] text-muted-foreground">
                      Resolved by {i.resolved_by || i.handled_by} · {when(i.handled_at)}
                    </span>
                  ) : i.handled_by ? (
                    <span className="text-[11px] text-muted-foreground">With {i.handled_by}</span>
                  ) : null}
                  <div className="flex flex-wrap gap-1.5">
                    {i.status === "OPEN" ? (
                      <button
                        type="button"
                        disabled={busy === i.entry_id}
                        onClick={() => update(i, "IN_PROGRESS")}
                        className="rounded-md border border-border px-2 py-1 text-xs font-semibold hover:bg-muted disabled:opacity-50"
                      >
                        Start
                      </button>
                    ) : null}
                    {i.status === "OPEN" || i.status === "IN_PROGRESS" ? (
                      <button
                        type="button"
                        disabled={busy === i.entry_id}
                        onClick={() => update(i, "WAITING_FOR_CUSTOMER")}
                        className="rounded-md border border-border px-2 py-1 text-xs font-semibold hover:bg-muted disabled:opacity-50"
                      >
                        Waiting for customer
                      </button>
                    ) : null}
                    {i.status !== "DONE" ? (
                      <button
                        type="button"
                        disabled={busy === i.entry_id}
                        onClick={() => update(i, "DONE")}
                        className="rounded-md bg-primary px-2 py-1 text-xs font-semibold text-primary-foreground hover:opacity-90 disabled:opacity-50"
                      >
                        Resolve
                      </button>
                    ) : (
                      <button
                        type="button"
                        disabled={busy === i.entry_id}
                        onClick={() => update(i, "OPEN")}
                        className="rounded-md border border-border px-2 py-1 text-xs font-semibold hover:bg-muted disabled:opacity-50"
                      >
                        Reopen
                      </button>
                    )}
                  </div>
                </div>
                {openDetail === i.entry_id && i.client_id ? (
                  <div className="space-y-4 lg:col-span-3">
                    <ClientInvoices clientId={i.client_id} />
                    <div className="surface-card overflow-hidden">
                      <ConversationView clientId={i.client_id} clientName={i.client_name} />
                    </div>
                  </div>
                ) : null}
              </li>
            ))}
            {!isLoading && visible.length === 0 ? (
              <li className="px-4 py-8 text-center text-sm text-muted-foreground">Nothing here.</li>
            ) : null}
          </ul>
          <Pager {...pager} />
        </Panel>
      </div>
    </>
  );
}
