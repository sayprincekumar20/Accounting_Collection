// SERVER-ONLY. AI assistant: find an escalation or a system notification, load what it needs (client,
// conversations, promises, sends), diagnose it, and read / write its history.
import { fetchAllDataTableRows } from "@/lib/tables";
import { coreFetch } from "@/lib/core-client";
import { logIssueEvent } from "@/lib/actions";
import {
  diagnoseEscalation,
  diagnoseSystem,
  issueKind,
  type EscalationDiagnosis,
  type IssueKind,
  type SystemDiagnosis,
} from "@/lib/issue-diagnosis";

type Row = Record<string, unknown>;
const s = (v: unknown) => (v == null ? "" : String(v));
const at = (r: Row) => new Date(s(r["timestamp"]) || s(r["createdAt"])).getTime() || 0;
const rows = (id: string) => fetchAllDataTableRows<Row>(id).catch(() => [] as Row[]);
export const ISSUE_TABLES = {
  escalations: "ANfkZZDIrDuC4RjK",
  clients: "rJpqXxmxhqJnlLrJ",
  conversations: "2WtfkEaHiBSzgItW",
  promises: "JyGFOqTqI3QXHJbb",
  logs: "a32Z5oGcNi0xzefb",
  health: "vu4Ar3YK7tj0VaKy",
};

/** By entry id, or by Ref (newest row with that Ref: system Refs can repeat within a second). */
export function findIssue(all: Row[], refOrId: string): Row | undefined {
  const q = refOrId.trim();
  if (!q) return undefined;
  const byId = all.find((r) => s(r["entry_id"]) === q);
  if (byId) return byId;
  return all
    .filter((r) => s(r["ref"]).toLowerCase() === q.toLowerCase())
    .sort((a, b) => at(b) - at(a))[0];
}

export interface IssueHistoryLine {
  event: string;
  summary: string;
  actor: string;
  at: string;
}
export async function issueHistory(issueId: string): Promise<IssueHistoryLine[]> {
  try {
    const res = await coreFetch(`/v1/issues/history?issue_id=${encodeURIComponent(issueId)}`, {
      method: "GET",
      actor: "dashboard",
    });
    if (!res.ok) return [];
    return ((await res.json()) as { items?: IssueHistoryLine[] }).items ?? [];
  } catch {
    return [];
  }
}

/** n8n's workflow runs are retired: an old notice's run cannot be looked up any more. */
export async function executionDetails(executionId: string): Promise<{
  available: boolean;
  note?: string;
  status?: string;
  stopped_at?: string;
  node?: string;
  error?: string;
}> {
  return {
    available: false,
    note: executionId
      ? "This notice is from n8n, which is retired: its run can no longer be looked up."
      : "No run id in the notification.",
  };
}

export interface IssueDiagnosis {
  kind: IssueKind;
  issue_id: string;
  ref: string;
  status: string;
  recorded_at: string;
  client_id: string;
  client_name: string;
  diagnosis: SystemDiagnosis | EscalationDiagnosis;
  execution?: Awaited<ReturnType<typeof executionDetails>>;
  related_health_alerts?: {
    title: string;
    detail: string;
    suggested_fix: string;
    last_seen: string;
  }[];
  history: IssueHistoryLine[];
}

export async function diagnoseIssue(
  refOrId: string,
  now = Date.now(),
): Promise<IssueDiagnosis | null> {
  const all = await rows(ISSUE_TABLES.escalations);
  const row = findIssue(all, refOrId);
  if (!row) return null;
  const kind = issueKind(row);
  const issueId = s(row["entry_id"]) || s(row["id"]);
  const base = {
    kind,
    issue_id: issueId,
    ref: s(row["ref"]),
    status: (s(row["status"]) || "OPEN").toUpperCase(),
    recorded_at: s(row["timestamp"]),
    client_id: s(row["client_id"]),
    client_name: s(row["client_name"]),
  };
  if (kind === "SYSTEM") {
    const diagnosis = diagnoseSystem(row, all, now);
    const [execution, health, history] = await Promise.all([
      executionDetails(diagnosis.failure.execution_id),
      rows(ISSUE_TABLES.health),
      issueHistory(issueId),
    ]);
    const wf = diagnosis.failure.workflow.toLowerCase();
    const related = health
      .filter((h) => s(h["status"]).toLowerCase() === "open")
      .filter(
        (h) =>
          !wf ||
          `${s(h["title"])} ${s(h["detail"])} ${s(h["affected"])}`
            .toLowerCase()
            .includes(wf.slice(0, 12)),
      )
      .slice(0, 5)
      .map((h) => ({
        title: s(h["title"]),
        detail: s(h["detail"]).slice(0, 300),
        suggested_fix: s(h["suggested_fix"]),
        last_seen: s(h["last_seen"]),
      }));
    return { ...base, diagnosis, execution, related_health_alerts: related, history };
  }
  const [clients, conversations, promises, logs, history] = await Promise.all([
    rows(ISSUE_TABLES.clients),
    rows(ISSUE_TABLES.conversations),
    rows(ISSUE_TABLES.promises),
    rows(ISSUE_TABLES.logs),
    issueHistory(issueId),
  ]);
  const key = s(row["client_id"]).split("___")[0]!.trim().toLowerCase();
  const client =
    clients.find((c) => s(c["client_id"]) === s(row["client_id"])) ??
    clients.find(
      (c) =>
        s(c["client_id"]).split("___")[0]!.trim().toLowerCase() === key &&
        s(c["status"]).toUpperCase() !== "INACTIVE",
    );
  const diagnosis = diagnoseEscalation(row, { client, conversations, promises, logs, now });
  return { ...base, diagnosis, history };
}

/**
 * Record the AI's diagnosis in the issue's history, once: a repeat of the same diagnosis within 6 hours is
 * not recorded again (asking twice does not fill the history).
 */
export async function recordDiagnosis(
  d: IssueDiagnosis,
  actor: string,
  now = Date.now(),
): Promise<boolean> {
  const summary =
    d.diagnosis.kind === "SYSTEM"
      ? `${d.diagnosis.category}: ${d.diagnosis.root_cause}`
      : `${d.diagnosis.type}: ${d.diagnosis.next_steps[0] ?? ""}`;
  const recent = d.history.some(
    (h) =>
      h.event === "DIAGNOSIS" &&
      h.summary === summary.slice(0, 1000) &&
      now - Date.parse(h.at) < 6 * 3600000,
  );
  if (recent) return false;
  await logIssueEvent({
    issue_id: d.issue_id,
    issue_kind: d.kind,
    ref: d.ref,
    event: "DIAGNOSIS",
    summary,
    detail: d.diagnosis,
    actor: `AI assistant (asked by ${actor})`,
  });
  return true;
}
