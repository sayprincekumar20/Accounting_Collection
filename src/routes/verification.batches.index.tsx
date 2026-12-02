import { useState } from "react";
import { createFileRoute, Link, useNavigate } from "@tanstack/react-router";
import { useQuery } from "@tanstack/react-query";
import { AppShell } from "@/components/AppShell";
import { Panel, RefreshButton } from "@/components/collections/Bits";
import { VerificationTabs } from "@/components/verification/VerificationTabs";
import { BATCH_TONE, dvRequest, when, type BatchHead, type BatchReport } from "@/lib/dv";

export const Route = createFileRoute("/verification/batches/")({
  head: () => ({ meta: [{ title: "Batch Check | Document Verification" }] }),
  component: BatchesPage,
});

type Overview = { channel: string; active: number; checked: number; left: number };
type Choice = { id: string; name: string | null; number: string | null; checked: boolean };
type Choices = { total: number; items: Choice[] };

function BatchesPage() {
  const navigate = useNavigate();
  const channels = useQuery({
    queryKey: ["dv-batch-channels"],
    queryFn: () => dvRequest<{ channels: string[] }>("/api/dv-batches/channels"),
  });
  const list = useQuery({
    queryKey: ["dv-batches"],
    queryFn: () => dvRequest<{ items: BatchHead[] }>("/api/dv-batches"),
    refetchInterval: 15000,
  });
  const [channel, setChannel] = useState("");
  const [status, setStatus] = useState<"Active" | "Inactive">("Active");
  const [mode, setMode] = useState<"next" | "pick">("next");
  const [search, setSearch] = useState("");
  const [picked, setPicked] = useState<string[]>([]); // account ids, in the order chosen = priority
  const [size, setSize] = useState(20);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const overview = useQuery({
    queryKey: ["dv-batch-overview", channel, status],
    enabled: !!channel,
    queryFn: () =>
      dvRequest<Overview>(
        `/api/dv-batches/overview?channel=${encodeURIComponent(channel)}&status=${status}`,
      ),
  });
  const o = overview.data;
  const choices = useQuery({
    queryKey: ["dv-batch-accounts", channel, status, search],
    enabled: !!channel && mode === "pick",
    queryFn: () =>
      dvRequest<Choices>(
        `/api/dv-batches/accounts?channel=${encodeURIComponent(channel)}&status=${status}` +
          `&q=${encodeURIComponent(search)}`,
      ),
  });
  const names = new Map((choices.data?.items ?? []).map((c) => [c.id, c.name || c.number || c.id]));
  const toggle = (id: string) =>
    setPicked((p) => (p.includes(id) ? p.filter((x) => x !== id) : [...p, id].slice(0, 200)));
  const changeFilter = (fn: () => void) => {
    fn();
    setPicked([]); // the chosen customers belong to one channel + status
  };

  async function start() {
    setBusy(true);
    setError(null);
    try {
      const b = await dvRequest<BatchReport>("/api/dv-batches", {
        method: "POST",
        body: JSON.stringify(
          mode === "pick" ? { channel, status, account_ids: picked } : { channel, status, size },
        ),
      });
      await navigate({ to: "/verification/batches/$batchId", params: { batchId: b.id } });
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }

  const field = "h-9 rounded-lg border border-border bg-background px-2.5 text-sm";
  return (
    <AppShell
      title="Document Verification"
      subtitle="Check the documents of accounts by channel and Customer Status, or pick customers yourself (no status changes, no emails)"
      actions={<RefreshButton isFetching={list.isFetching} onRefresh={() => list.refetch()} />}
    >
      <VerificationTabs active="batches" />

      <Panel
        title="New batch"
        description="Accounts not checked in the last 12 months (or pick the customers yourself)"
      >
        <div className="flex flex-wrap items-end gap-3 px-4 py-4">
          <label className="text-sm">
            <span className="block text-xs font-semibold text-muted-foreground">Channel</span>
            <select
              value={channel}
              onChange={(e) => changeFilter(() => setChannel(e.target.value))}
              className={`${field} min-w-[260px]`}
            >
              <option value="">Choose a channel…</option>
              {(channels.data?.channels ?? []).map((c) => (
                <option key={c} value={c}>
                  {c}
                </option>
              ))}
            </select>
          </label>
          <label className="text-sm">
            <span className="block text-xs font-semibold text-muted-foreground">
              Customer Status
            </span>
            <select
              value={status}
              onChange={(e) =>
                changeFilter(() => setStatus(e.target.value as "Active" | "Inactive"))
              }
              className={`${field} w-32`}
            >
              <option value="Active">Active</option>
              <option value="Inactive">Inactive</option>
            </select>
          </label>
          <label className="text-sm">
            <span className="block text-xs font-semibold text-muted-foreground">Accounts</span>
            <select
              value={mode}
              onChange={(e) => setMode(e.target.value as "next" | "pick")}
              className={`${field} w-48`}
            >
              <option value="next">Next accounts not checked</option>
              <option value="pick">Pick customers by name</option>
            </select>
          </label>
          {mode === "next" ? (
            <label className="text-sm">
              <span className="block text-xs font-semibold text-muted-foreground">Batch size</span>
              <input
                type="number"
                min={1}
                max={200}
                value={size}
                onChange={(e) => setSize(Number(e.target.value) || 20)}
                className={`${field} w-24`}
              />
            </label>
          ) : null}
          <button
            type="button"
            disabled={
              !channel || busy || (mode === "pick" ? picked.length === 0 : !o || o.left === 0)
            }
            onClick={start}
            className="h-9 rounded-lg bg-primary px-4 text-sm font-semibold text-primary-foreground disabled:opacity-50"
          >
            {busy
              ? "Starting…"
              : mode === "pick"
                ? `Start batch (${picked.length} chosen)`
                : "Start batch"}
          </button>
        </div>
        {channel ? (
          <div className="grid grid-cols-3 gap-3 px-4 pb-4 text-sm sm:max-w-xl">
            {overview.isLoading ? (
              <p className="col-span-3 text-muted-foreground">Counting {status} accounts…</p>
            ) : o ? (
              <>
                <Count label={`${status} accounts`} value={o.active} />
                <Count label="Checked" value={o.checked} />
                <Count label="Left to check" value={o.left} strong />
              </>
            ) : null}
          </div>
        ) : null}
        {channel && mode === "pick" ? (
          <div className="mx-4 mb-4 rounded-lg border border-border">
            <div className="flex flex-wrap items-center gap-3 border-b border-border px-3 py-2">
              <input
                value={search}
                onChange={(e) => setSearch(e.target.value)}
                placeholder="Search customer name or number…"
                className={`${field} w-72`}
              />
              <span className="text-xs text-muted-foreground">
                {choices.data ? `${choices.data.items.length} of ${choices.data.total} shown` : ""}
                {" · click names in the order you want them checked (first = highest priority)"}
              </span>
              {picked.length ? (
                <button
                  type="button"
                  onClick={() => setPicked([])}
                  className="text-xs font-semibold text-primary hover:underline"
                >
                  Clear chosen
                </button>
              ) : null}
            </div>
            {picked.length ? (
              <ol className="flex flex-wrap gap-1.5 border-b border-border px-3 py-2 text-xs">
                {picked.map((id, i) => (
                  <li key={id}>
                    <button
                      type="button"
                      onClick={() => toggle(id)}
                      title="Remove"
                      className="rounded-full bg-primary/10 px-2.5 py-1 font-semibold text-primary"
                    >
                      {i + 1}. {names.get(id) ?? id} ×
                    </button>
                  </li>
                ))}
              </ol>
            ) : null}
            <div className="max-h-72 overflow-y-auto">
              {choices.isLoading ? (
                <p className="px-3 py-4 text-sm text-muted-foreground">Loading customers…</p>
              ) : !choices.data?.items.length ? (
                <p className="px-3 py-4 text-sm text-muted-foreground">No customers found.</p>
              ) : (
                <ul className="divide-y divide-border text-sm">
                  {choices.data.items.map((c) => {
                    const at = picked.indexOf(c.id);
                    return (
                      <li key={c.id}>
                        <button
                          type="button"
                          onClick={() => toggle(c.id)}
                          className={`flex w-full items-center gap-3 px-3 py-2 text-left hover:bg-muted/60 ${at >= 0 ? "bg-primary/5" : ""}`}
                        >
                          <span className="w-6 text-xs font-bold tabular-nums text-primary">
                            {at >= 0 ? at + 1 : ""}
                          </span>
                          <span className="flex-1 font-medium">{c.name || "(no name)"}</span>
                          <span className="text-xs text-muted-foreground">{c.number || ""}</span>
                          {c.checked ? (
                            <span className="rounded-full bg-muted px-2 py-0.5 text-[11px]">
                              checked
                            </span>
                          ) : null}
                        </button>
                      </li>
                    );
                  })}
                </ul>
              )}
            </div>
          </div>
        ) : null}
        {overview.error ? (
          <p className="px-4 pb-4 text-sm text-destructive">{(overview.error as Error).message}</p>
        ) : null}
        {error ? <p className="px-4 pb-4 text-sm text-destructive">{error}</p> : null}
        <p className="px-4 pb-4 text-xs text-muted-foreground">
          About 1-3 minutes per account, 2 at a time. Each file is read once (cached). Results go to
          Document expiry; accounts that need a decision to Reviews; missing or expired documents
          are requested from the batch report.
        </p>
      </Panel>

      <div className="mt-5">
        <Panel title="Batches" description="Newest first">
          {!list.data?.items.length ? (
            <p className="px-4 py-6 text-sm text-muted-foreground">No batches yet.</p>
          ) : (
            <div className="overflow-x-auto">
              <table className="w-full min-w-[760px] text-sm">
                <thead>
                  <tr className="border-b border-border text-left text-[11px] uppercase tracking-wider text-muted-foreground">
                    <th className="px-4 py-2.5 font-semibold">Batch</th>
                    <th className="px-4 py-2.5 font-semibold">Channel</th>
                    <th className="px-4 py-2.5 font-semibold">Progress</th>
                    <th className="px-4 py-2.5 font-semibold">Status</th>
                    <th className="px-4 py-2.5 font-semibold">Started</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-border">
                  {list.data.items.map((b) => (
                    <tr key={b.id} className="hover:bg-muted/60">
                      <td className="px-4 py-3 font-semibold">
                        <Link
                          to="/verification/batches/$batchId"
                          params={{ batchId: b.id }}
                          className="text-primary hover:underline"
                        >
                          Batch {b.number}
                        </Link>
                      </td>
                      <td className="px-4 py-3">
                        {b.channel}
                        {b.customer_status === "Inactive" ? (
                          <span className="ml-2 rounded-full bg-muted px-2 py-0.5 text-[11px] font-semibold">
                            Inactive
                          </span>
                        ) : null}
                      </td>
                      <td className="px-4 py-3 tabular-nums">
                        {b.done} / {b.size}
                      </td>
                      <td className="px-4 py-3">
                        <span
                          className={`rounded-full px-2.5 py-0.5 text-[11px] font-semibold ${BATCH_TONE[b.status] ?? "bg-muted"}`}
                        >
                          {b.status}
                        </span>
                      </td>
                      <td className="px-4 py-3 text-xs">
                        {when(b.created_at)} · {b.created_by || "—"}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </Panel>
      </div>
    </AppShell>
  );
}

function Count({ label, value, strong }: { label: string; value: number; strong?: boolean }) {
  return (
    <div className="rounded-lg border border-border bg-card p-3">
      <p className="text-[11px] uppercase tracking-wider text-muted-foreground">{label}</p>
      <p className={`text-xl tabular-nums ${strong ? "font-bold text-primary" : "font-semibold"}`}>
        {value}
      </p>
    </div>
  );
}
