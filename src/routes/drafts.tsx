import { createFileRoute } from "@tanstack/react-router";
import { useMemo, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { AppShell } from "@/components/AppShell";
import { Panel, RefreshButton } from "@/components/collections/Bits";
import { SkeletonRows } from "@/components/collections/Skeleton";
import {
  DRAFT_VIEWS,
  actionsTaken,
  companyOf,
  countByView,
  inView,
  needsCloseLook,
  type DraftView,
  type ReplyDraft,
} from "@/lib/reply-drafts";

export const Route = createFileRoute("/drafts")({
  head: () => ({ meta: [{ title: "Reply drafts | Rare Global Food Collections" }] }),
  component: DraftsPage,
});

function DraftsPage() {
  const [view, setView] = useState<DraftView>("review");
  const qc = useQueryClient();
  const { data, isLoading, isFetching, refetch, error } = useQuery({
    queryKey: ["core-drafts"],
    queryFn: async () => {
      const r = await fetch("/api/core-drafts");
      if (!r.ok) throw new Error("The backend could not be reached");
      return (await r.json()) as { configured?: boolean; drafts: ReplyDraft[] };
    },
    refetchInterval: 60_000,
  });
  const decide = useMutation({
    mutationFn: async (v: { id: number; status: "approved" | "rejected" }) => {
      const r = await fetch("/api/core-drafts", {
        method: "PATCH",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(v),
      });
      if (!r.ok) throw new Error("Could not save the decision");
    },
    onSuccess: () => qc.invalidateQueries({ queryKey: ["core-drafts"] }),
  });
  const rows = useMemo(() => data?.drafts ?? [], [data]);
  const counts = countByView(rows);
  const shown = rows.filter((d) => inView(d, view));

  return (
    <AppShell
      title="Reply drafts"
      subtitle="What the reply agent would answer to client messages · nothing is sent while sending is locked"
      actions={<RefreshButton isFetching={isFetching} onRefresh={() => refetch()} />}
    >
      <div className="mb-4 flex flex-wrap gap-2" role="tablist">
        {DRAFT_VIEWS.map((v) => (
          <button
            key={v.id}
            role="tab"
            aria-selected={view === v.id}
            title={v.hint}
            onClick={() => setView(v.id)}
            className={`rounded-full px-4 py-1.5 text-sm font-semibold ${
              view === v.id
                ? "bg-primary text-primary-foreground"
                : "border border-border hover:bg-muted"
            }`}
          >
            {v.label} ({counts[v.id]})
          </button>
        ))}
      </div>
      {data && data.configured === false && (
        <p className="mb-4 rounded-md border border-border p-3 text-sm">
          The backend is not connected to this dashboard yet (CORE_URL and CORE_API_KEY are not
          set).
        </p>
      )}
      {error && <p className="mb-4 text-sm text-red-600">{(error as Error).message}</p>}
      <Panel
        title={DRAFT_VIEWS.find((v) => v.id === view)!.label}
        description={DRAFT_VIEWS.find((v) => v.id === view)!.hint}
      >
        {isLoading ? (
          <SkeletonRows />
        ) : shown.length === 0 ? (
          <p className="p-6 text-sm text-muted-foreground">Nothing here.</p>
        ) : (
          <ul className="divide-y divide-border">
            {shown.map((d) => (
              <DraftCard
                key={d.id}
                d={d}
                busy={decide.isPending}
                onDecide={(status) => decide.mutate({ id: d.id, status })}
              />
            ))}
          </ul>
        )}
      </Panel>
    </AppShell>
  );
}

function DraftCard({
  d,
  busy,
  onDecide,
}: {
  d: ReplyDraft;
  busy: boolean;
  onDecide: (s: "approved" | "rejected") => void;
}) {
  const actions = actionsTaken(d);
  return (
    <li className="grid gap-3 p-4 md:grid-cols-2">
      <div>
        <div className="mb-1 text-sm font-semibold">
          {companyOf(d.client_id)}{" "}
          <span className="font-normal text-muted-foreground">
            · {d.channel} · {new Date(d.created_at).toLocaleString()}
          </span>
        </div>
        <p className="text-xs uppercase tracking-wide text-muted-foreground">Client wrote</p>
        <p className="whitespace-pre-wrap rounded-md bg-muted p-2 text-sm">
          {d.inbound_text || "(not stored)"}
        </p>
      </div>
      <div>
        <p className="text-xs uppercase tracking-wide text-muted-foreground">
          {d.status === "suppressed"
            ? "Agent would have said (held back, not to be sent)"
            : "Agent reply"}
        </p>
        <p className="whitespace-pre-wrap rounded-md border border-border p-2 text-sm">
          {d.reply_text || "(no reply)"}
        </p>
        <div className="mt-2 flex flex-wrap gap-1.5 text-xs">
          {actions.map((a) => (
            <span key={a} className="rounded-full bg-muted px-2 py-0.5">
              {a}
            </span>
          ))}
          {d.guard_notes.map((n) => (
            <span key={n} className="rounded-full bg-amber-100 px-2 py-0.5 text-amber-900">
              {n}
            </span>
          ))}
        </div>
        {d.summary && <p className="mt-2 text-xs text-muted-foreground">{d.summary}</p>}
        {d.status === "draft" ? (
          <div className="mt-3 flex gap-2">
            <button
              disabled={busy}
              onClick={() => onDecide("approved")}
              className="rounded-md bg-primary px-3 py-1.5 text-sm font-semibold text-primary-foreground disabled:opacity-50"
            >
              {needsCloseLook(d) ? "Approve anyway" : "Approve"}
            </button>
            <button
              disabled={busy}
              onClick={() => onDecide("rejected")}
              className="rounded-md border border-border px-3 py-1.5 text-sm font-semibold hover:bg-muted disabled:opacity-50"
            >
              Reject
            </button>
          </div>
        ) : (
          d.reviewed_by && (
            <p className="mt-2 text-xs text-muted-foreground">
              {d.status} by {d.reviewed_by}
            </p>
          )
        )}
      </div>
    </li>
  );
}
