import { useQuery } from "@tanstack/react-query";
import { useCallback, useMemo, useState } from "react";

// Channel / Sub Channel / Customer Status / Account Level (CRM Accounts). Hidden while the switch is on n8n.
interface Options {
  mode: "n8n" | "shadow" | "core";
  channel?: { value: string; accounts: number }[];
  sub_channel?: { value: string; accounts: number }[];
  status?: { value: string; accounts: number }[];
  level?: { value: string; accounts: number }[];
}
export type AccountFilter = { channel: string; sub_channel: string; status: string; level: string };
const EMPTY: AccountFilter = { channel: "", sub_channel: "", status: "", level: "" };
const LABELS: Record<keyof AccountFilter, string> = {
  channel: "Channel",
  sub_channel: "Sub Channel",
  status: "Customer Status",
  level: "Account Level",
};

/** `allow(client_id)` is true for every client when no filter is set; the bar is `null` while the switch is on n8n. */
export function useAccountFilter() {
  const [value, setValue] = useState<AccountFilter>(EMPTY);
  const active = Object.values(value).some(Boolean);
  const options = useQuery({
    queryKey: ["account-filter-options"],
    staleTime: 300_000,
    queryFn: async (): Promise<Options> => {
      const r = await fetch("/api/account-filters");
      return r.ok ? ((await r.json()) as Options) : { mode: "n8n" };
    },
  });
  const ids = useQuery({
    queryKey: ["account-filter-ids", value],
    enabled: active && options.data?.mode !== "n8n",
    staleTime: 60_000,
    queryFn: async () => {
      const qs = (Object.keys(value) as (keyof AccountFilter)[])
        .filter((k) => value[k])
        .map((k) => `${k}=${encodeURIComponent(value[k])}`)
        .join("&");
      const r = await fetch(`/api/account-filters?${qs}`);
      const out = (await r.json()) as {
        client_ids?: string[];
        matched?: number;
        unmatched?: number;
      };
      return out;
    },
  });
  const set = useMemo(
    () => (ids.data?.client_ids ? new Set(ids.data.client_ids) : null),
    [ids.data],
  );
  const n8nMode = options.data?.mode === "n8n";
  const allow = useCallback(
    (clientId: string) => !active || n8nMode || !set || set.has(clientId),
    [active, n8nMode, set],
  );
  const shown = options.data && options.data.mode !== "n8n";
  const bar = shown ? (
    <div
      className="flex flex-wrap items-end gap-3 rounded-md border bg-card p-3"
      data-testid="account-filters"
    >
      {(Object.keys(LABELS) as (keyof AccountFilter)[]).map((k) => (
        <label key={k} className="flex flex-col gap-1 text-xs text-muted-foreground">
          {LABELS[k]}
          <select
            className="h-9 min-w-40 rounded-md border bg-background px-2 text-sm text-foreground"
            value={value[k]}
            onChange={(e) => setValue({ ...value, [k]: e.target.value })}
          >
            <option value="">All</option>
            {(options.data?.[k] ?? []).map((o) => (
              <option key={o.value} value={o.value}>
                {o.value} ({o.accounts})
              </option>
            ))}
          </select>
        </label>
      ))}
      {active && (
        <button className="h-9 rounded-md border px-3 text-sm" onClick={() => setValue(EMPTY)}>
          Clear filters
        </button>
      )}
      {active && ids.data && (
        <span className="text-xs text-muted-foreground">
          {ids.data.client_ids?.length ?? 0} clients match. {ids.data.unmatched ?? 0} clients have
          no linked CRM account (they only show with no filter set).
        </span>
      )}
    </div>
  ) : null;
  return { bar, allow, active };
}
