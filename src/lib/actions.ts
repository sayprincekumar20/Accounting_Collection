// SERVER-ONLY. Actions shared by the dashboard buttons and the AI assistant, all through the backend (n8n is retired).
//  - approveClients: Collection Approvals: approval valid for the current week (Mon-Sun).
//  - contactClients / sendReminder: retired one-off sends: the reminder engine sends on its schedule after approval.
//  - callNow: "Call again" for a client Grace could not reach.
import { saveApprovals, type ApprovalItems, type ApprovalOrigin } from "@/lib/approvals-engine";
import { saveIssueEvent, saveIssueStatus, type IssueEventIn } from "@/lib/issues-engine";
import { coreFetch } from "@/lib/core-client";
import type { QueueRefresh } from "@/lib/queue-after-approval";

export interface ApprovalItem {
  client_id: string;
  client_name?: string;
  approved: boolean;
  note?: string;
  allow_multibranch?: boolean;
}

export async function approveClients(
  approvedBy: string,
  items: ApprovalItem[],
  origin: ApprovalOrigin = { source: "assistant" },
): Promise<{ ok: boolean; saved: number; queue: QueueRefresh | null }> {
  const out = await saveApprovals(
    items.slice(0, 500) as unknown as ApprovalItems,
    approvedBy.slice(0, 80),
    origin,
  );
  return { ok: true, saved: out.saved, queue: out.queue };
}

/**
 * Runs the contact process for these client names; returns the plan text. The n8n command accepts up to 300
 * names and runs lists over 20 in batches of 20 by itself (one AR report for the whole list). Calls from the
 * dashboard buttons and the assistant tool keep the default of 20; the contact-list flow passes a higher limit.
 */
export async function contactClients(
  requestedBy: string,
  names: string[],
  force = false,
  max = 20,
): Promise<{ reply: string }> {
  const list = names
    .map((n) => String(n || "").trim())
    .filter(Boolean)
    .slice(0, Math.min(Math.max(1, max), 300));
  if (!list.length) throw new Error("No client names");
  return {
    reply:
      "Nothing was sent. The reminder engine sends texts and calls by itself after approval, on its schedule (one text and one call per client per week). Use 'Call again' for a client Grace could not reach.",
  };
}

/** Reminder engine: the same button calls the client's unreached call row (the engine keeps every lock and limit). */
async function callAgainViaCore(
  requestedBy: string,
  clientId: string,
): Promise<{ ok: boolean; reply: string }> {
  const actor = requestedBy.slice(0, 80) + " (dashboard)";
  const list = await coreFetch("/v1/engine/queue?kind=CALL&status=CALL_NOT_REACHED", {
    method: "GET",
    actor,
  });
  if (!list.ok) throw new Error(`Reading the call queue failed (${list.status})`);
  const rows =
    ((await list.json()) as { rows?: { id: number; group_key: string; status?: string }[] }).rows ??
    [];
  const row = rows.find((r) => r.group_key === clientId && r.status === "CALL_NOT_REACHED");
  if (!row)
    return {
      ok: false,
      reply: "Grace has not reached this client yet, so there is no call to repeat.",
    };
  const res = await coreFetch(`/v1/engine/queue/${row.id}/call-again`, { method: "POST", actor });
  if (!res.ok) throw new Error(`Starting the call failed (${res.status})`);
  const result = String(((await res.json()) as { result?: string }).result ?? "");
  const text: Record<string, string> = {
    STARTED: "The call has started.",
    BLOCKED: "The call was blocked (open promise, outbound lock or provider). Nothing was called.",
    WAITING_QUOTA: "The daily call limit is reached. The call will go on the next working day.",
    REFUSED: "This call cannot be repeated right now.",
  };
  return { ok: result === "STARTED", reply: text[result] ?? `Result: ${result}` };
}

/** "Call again": ONE call with Grace to this client right now, no text (the engine keeps every lock and limit). */
export async function callNow(
  requestedBy: string,
  clientId: string,
): Promise<{ ok: boolean; reply: string }> {
  return callAgainViaCore(requestedBy, clientId);
}

/** Reminder composer (AI assistant): one-off reminders are retired; the reminder engine sends on its schedule. */
export async function sendReminder(_input: {
  requestedBy: string;
  clientId: string;
  channel: string;
  subject: string;
  body: string;
  dryRun?: boolean;
}): Promise<{ ok: boolean; message: string }> {
  return {
    ok: false,
    message:
      "Not sent. The reminder engine sends reminders on its schedule after approval; reply to a client from Messages instead.",
  };
}

/**
 * Escalations and system notifications: status (OPEN / IN_PROGRESS / DONE) and note on the row, saved in the backend (the same call the Escalations page makes). Returns how many rows were updated.
 */
export async function updateIssueStatus(
  entryId: string,
  status: "OPEN" | "IN_PROGRESS" | "WAITING_FOR_CUSTOMER" | "DONE",
  handledBy: string,
  note: string,
): Promise<number> {
  return (await saveIssueStatus({ entryId, status, handledBy, note })).updated;
}

/**
 * History of an escalation or a system notification: the AI's diagnosis, actions taken, status changes and the
 * final resolution, with who and when, saved in the backend. Data only.
 */
export async function logIssueEvent(e: IssueEventIn): Promise<void> {
  await saveIssueEvent(e);
}

/** Recovery actions of the AI assistant. They went through n8n, which is retired: nothing is run. */
export async function runRecoveryAction(
  action: "regenerate_statement_pdf" | "refresh_client_from_zoho",
  _clientId: string,
  _requestedBy: string,
): Promise<{ ok: boolean; message: string }> {
  return {
    ok: false,
    message:
      action === "regenerate_statement_pdf"
        ? "Not done: make a new statement by approving the client again (or Preview and Confirm) in Collection Approvals."
        : "Not needed: the backend reads Zoho by itself every few minutes.",
  };
}
