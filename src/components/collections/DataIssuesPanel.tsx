import { useMemo, useState } from "react";
import { SkeletonRows } from "@/components/collections/Skeleton";
import { downloadCsv } from "@/lib/csv";
import {
  KIND_INFO,
  KIND_ORDER,
  countByKind,
  filterIssues,
  type DataIssue,
  type IssueKind,
} from "@/lib/data-issues";

const control =
  "h-9 rounded-lg border border-border bg-background px-2.5 text-sm focus:outline-none focus:ring-2 focus:ring-primary/40";

/** The Data issues tab of Contacts to Fix: problems in the Zoho data itself, one row per finding. */
export function DataIssuesPanel({
  issues,
  loading,
  failed,
}: {
  issues: DataIssue[];
  loading: boolean;
  failed: boolean;
}) {
  const [kind, setKind] = useState<IssueKind | "all">("all");
  const [q, setQ] = useState("");
  const counts = useMemo(() => countByKind(issues), [issues]);
  const rows = useMemo(() => filterIssues(issues, kind, q), [issues, kind, q]);

  return (
    <div className="surface-card overflow-hidden">
      <div className="grid grid-cols-2 gap-2 border-b border-border p-3 md:grid-cols-4 xl:grid-cols-7">
        {KIND_ORDER.map((k) => (
          <button
            key={k}
            type="button"
            onClick={() => {
              setKind(kind === k ? "all" : k);
            }}
            aria-pressed={kind === k}
            title={KIND_INFO[k].hint}
            className={`rounded-lg border px-3 py-2 text-left ${kind === k ? "border-primary bg-primary/10" : "border-border hover:bg-muted"}`}
          >
            <span className="block text-xl font-semibold tabular-nums">{counts[k]}</span>
            <span className="block text-xs text-muted-foreground">{KIND_INFO[k].label}</span>
          </button>
        ))}
      </div>
      <div className="flex flex-wrap items-center gap-2.5 border-b border-border p-3">
        <input
          value={q}
          onChange={(e) => {
            setQ(e.target.value);
          }}
          placeholder="Search customer name, email, phone…"
          aria-label="Search"
          className={`${control} min-w-[220px] flex-1`}
        />
        <button
          type="button"
          onClick={() => {
            downloadCsv(
              "data-issues",
              ["Issue", "What we found", "How to fix in Zoho"],
              rows.map((r) => [KIND_INFO[r.kind].label, r.what, r.fix]),
            );
          }}
          className="h-9 rounded-lg border border-border px-3 text-sm font-semibold hover:bg-muted"
        >
          Export CSV
        </button>
      </div>
      <p className="border-b border-border bg-muted/30 px-4 py-2 text-xs text-muted-foreground">
        {kind === "all"
          ? "Problems in the Zoho data itself. Fix them in Zoho CRM; this list updates after the next sync. The 'Can't be reached' tab lists clients with no contact at all."
          : KIND_INFO[kind].hint}
      </p>
      {loading ? <SkeletonRows /> : null}
      {failed ? (
        <p className="px-4 py-6 text-sm text-destructive">
          Could not load the data check from the backend.
        </p>
      ) : null}
      <ul className="divide-y divide-border">
        {rows.map((r) => (
          <li key={r.id} className="grid gap-1 px-4 py-3 md:grid-cols-[0.9fr_2.4fr_1.5fr] md:gap-3">
            <span className="text-sm font-semibold">{KIND_INFO[r.kind].label}</span>
            <span className="min-w-0 break-words text-sm">{r.what}</span>
            <span className="text-xs text-muted-foreground">{r.fix}</span>
          </li>
        ))}
        {!loading && !failed && !rows.length ? (
          <li className="px-4 py-10 text-center text-sm text-muted-foreground">
            {issues.length ? "Nothing matches." : "No data issues found."}
          </li>
        ) : null}
      </ul>
    </div>
  );
}
