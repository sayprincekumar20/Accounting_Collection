// Escalations kept by the backend (core/). Pure helpers, unit-tested in tests/escalations.test.ts.
export interface CoreEscalation {
  ref: string;
  client_id: string;
  client_name: string;
  channel: string;
  reason: string;
  summary: string;
  status: "open" | "in_progress" | "resolved";
  assigned_to: string;
  created_at: string;
  resolved_at: string | null;
}

export interface EscalationGroups {
  open: CoreEscalation[];
  in_progress: CoreEscalation[];
  resolved: CoreEscalation[];
}

/** Split by status, newest first. An unknown status counts as open so a case is never hidden. */
export function groupEscalations(rows: CoreEscalation[]): EscalationGroups {
  const out: EscalationGroups = { open: [], in_progress: [], resolved: [] };
  const sorted = [...rows].sort((a, b) => b.created_at.localeCompare(a.created_at));
  for (const r of sorted) {
    if (r.status === "in_progress") out.in_progress.push(r);
    else if (r.status === "resolved") out.resolved.push(r);
    else out.open.push(r);
  }
  return out;
}

/** "30m", "2h", "3d" since the case was raised; "" when the date cannot be read. */
export function escalationAge(createdAt: string, now: Date = new Date()): string {
  const t = Date.parse(createdAt);
  if (Number.isNaN(t)) return "";
  const minutes = Math.max(0, Math.floor((now.getTime() - t) / 60_000));
  if (minutes < 60) return `${minutes}m`;
  if (minutes < 1440) return `${Math.floor(minutes / 60)}h`;
  return `${Math.floor(minutes / 1440)}d`;
}
