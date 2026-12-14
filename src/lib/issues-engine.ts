// SERVER-ONLY. Saves the status of an escalation / system notification and its history in the backend. Used by the
// Escalations screen AND the AI assistant. DATA ONLY: nothing here sends a message or places a call.
import { coreFetch } from "@/lib/core-client";

export type IssueStatus = "OPEN" | "IN_PROGRESS" | "WAITING_FOR_CUSTOMER" | "DONE";
export interface IssueEventIn {
  issue_id: string;
  issue_kind: "ESCALATION" | "SYSTEM";
  ref: string;
  event: "DIAGNOSIS" | "ACTION" | "STATUS" | "RESOLUTION" | "NOTE";
  summary: string;
  detail?: unknown;
  actor: string;
}
interface StatusIn {
  entryId: string;
  status: IssueStatus;
  handledBy: string;
  note: string;
}

const nameFor = (v: string) => (v.trim() || "dashboard").slice(0, 80);

async function post(path: string, actor: string, body: unknown): Promise<Record<string, unknown>> {
  const res = await coreFetch(path, { method: "POST", actor: nameFor(actor), body });
  const out = (await res.json().catch(() => ({}))) as Record<string, unknown>;
  if (!res.ok || out["ok"] !== true)
    throw new Error(
      `backend ${path} failed (${res.status}): ${JSON.stringify(out["detail"] ?? out).slice(0, 200)}`,
    );
  return out;
}

export async function saveIssueStatus(
  a: StatusIn,
): Promise<{ updated: number; handledBy: "core" }> {
  const out = await post("/v1/escalations/status", a.handledBy, {
    entry_id: a.entryId,
    status: a.status,
    note: a.note.slice(0, 2000),
  });
  return { updated: Number(out["updated"]) || 0, handledBy: "core" };
}

export async function saveIssueEvent(e: IssueEventIn): Promise<{ handledBy: "core" }> {
  await post("/v1/issues/events", e.actor, { ...e, detail: e.detail ?? {} });
  return { handledBy: "core" };
}
