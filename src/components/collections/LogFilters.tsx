// One filter bar used by Overview, Clients, Queue, Reports and the channel pages. Each page keeps its OWN
// selection for the browser session (its "scope"): the pages give Status and Period different meanings
// (a channel on Overview, a due date on Clients…), so one shared selection used to empty other lists.
import { useEffect, type ReactNode } from "react";
import type { LogFilterState, RangeFilter, SourceFilter, StatusFilter } from "@/lib/log-filters";

const TEXT_STATUSES: { value: StatusFilter; label: string }[] = [
  { value: "all", label: "All statuses" },
  { value: "no_reply", label: "No reply yet" },
  { value: "replied", label: "Client replied" },
  { value: "needs_answer", label: "Needs answer" },
  { value: "answered", label: "Answered" },
  { value: "promised", label: "Promise to pay" },
  { value: "escalated", label: "Escalated" },
  { value: "bounced", label: "Not delivered (bounced or failed)" },
];
const VOICE_STATUSES: { value: StatusFilter; label: string }[] = [
  { value: "all", label: "All outcomes" },
  { value: "reached", label: "Reached (call connected)" },
  { value: "not_reached", label: "Call not reached" },
  { value: "promised", label: "Promise to pay" },
  { value: "escalated", label: "Escalated" },
];

export function LogFilterBar({
  filters,
  onChange,
  onClear,
  shown,
  total,
  unit,
  variant = "text",
  statusOptions,
  hideStatus = false,
  hideSource = false,
  hideRange = false,
  hideUntagged = false,
  rangeLabel,
  searchPlaceholder,
  children,
}: {
  filters: LogFilterState;
  onChange: (patch: Partial<LogFilterState>) => void;
  onClear: () => void;
  shown: number;
  total: number;
  /** What is counted, e.g. "messages" ("Showing 61 of 61 messages"). */
  unit?: string;
  variant?: "text" | "voice";
  /** Page-specific status options (first one should be the "all" option). */
  statusOptions?: { value: string; label: string }[] | undefined;
  hideStatus?: boolean | undefined;
  hideSource?: boolean | undefined;
  /** Hide the Period select (a page with its own date filter). */
  hideRange?: boolean | undefined;
  /** Hide the "before 14 Oct" source choice (a page that only holds recent rows, like the Queue). */
  hideUntagged?: boolean | undefined;
  /** Page-specific controls shown in the bar. */
  children?: ReactNode;
  /** What the period filters on, shown as the first option (e.g. "Any run date"). */
  rangeLabel?: string | undefined;
  searchPlaceholder?: string | undefined;
}) {
  const statuses = statusOptions ?? (variant === "voice" ? VOICE_STATUSES : TEXT_STATUSES);
  const foreign = !hideStatus && !statuses.some((s) => s.value === filters.status);
  useEffect(() => {
    if (foreign) onChange({ status: "all" });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [foreign]);
  const active =
    filters.q ||
    (!hideStatus && filters.status !== "all") ||
    (!hideRange && filters.range !== "all") ||
    (!hideSource && filters.source !== "all");
  const select =
    "h-9 rounded-lg border border-border bg-background px-2.5 text-sm text-foreground focus:outline-none focus:ring-2 focus:ring-primary/40";
  return (
    <div className="surface-card flex flex-wrap items-center gap-2.5 p-3">
      <input
        type="search"
        value={filters.q}
        onChange={(e) => onChange({ q: e.target.value })}
        placeholder={searchPlaceholder || "Search client, contact, email, phone…"}
        aria-label="Search"
        className={`${select} min-w-[220px] flex-1`}
      />
      {hideStatus ? null : (
        <select
          aria-label="Status"
          value={statuses.some((s) => s.value === filters.status) ? filters.status : "all"}
          onChange={(e) => onChange({ status: e.target.value as StatusFilter })}
          className={select}
        >
          {statuses.map((s) => (
            <option key={s.value} value={s.value}>
              {s.label}
            </option>
          ))}
        </select>
      )}
      {hideRange ? null : (
        <select
          aria-label="Period"
          value={filters.range}
          onChange={(e) => onChange({ range: e.target.value as RangeFilter })}
          className={select}
        >
          <option value="all">{rangeLabel || "Any time"}</option>
          <option value="today">Today</option>
          <option value="7d">Last 7 days</option>
          <option value="30d">Last 30 days</option>
        </select>
      )}
      {children}
      {hideSource ? null : (
        <select
          aria-label="Source"
          value={filters.source}
          onChange={(e) => onChange({ source: e.target.value as SourceFilter })}
          className={select}
        >
          <option value="all">All sources</option>
          <option value="weekly">Automatic (weekly run)</option>
          <option value="cliq">Manual (Contact now or assistant)</option>
          <option value="retry">Same-day retry</option>
          {hideUntagged ? null : <option value="untagged">Older, no source (before 14 Oct)</option>}
        </select>
      )}
      <span className="ml-auto text-xs text-muted-foreground tabular-nums">
        Showing {shown} of {total}
        {unit ? ` ${unit}` : ""}
      </span>
      {active ? (
        <button
          type="button"
          onClick={onClear}
          className="h-9 rounded-lg px-3 text-sm font-semibold text-primary hover:bg-muted"
        >
          Clear filters
        </button>
      ) : null}
    </div>
  );
}
