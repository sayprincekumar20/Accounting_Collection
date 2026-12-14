// Actions executed through the n8n backend, shared by the dashboard buttons and the AI assistant.
//  - approveClients: Collection Approvals (28): approval valid for the current week (Mon-Sun).
//  - contactClients: the contact command (21 -> 22 / 26): Zoho refresh, PDF, text, call, with all the usual
//    checks (approval, Sales Team, promise, 5+ branches, cooldown). Replaces the Zoho Cliq /call command:
//    Cliq no longer knows this key.
//  - sendReminderViaN8n: one reminder from the assistant's reminder composer (25_Dashboard_Reminder).
import { requireSecret } from "@/lib/env";
import { saveApprovals, type ApprovalItems, type ApprovalOrigin } from "@/lib/approvals-engine";
import { saveIssueEvent, saveIssueStatus, type IssueEventIn } from "@/lib/issues-engine";
import { coreFetch, switchMode } from "@/lib/core-client";

// Keys are server secrets (N8N_APPROVAL_SECRET, N8N_CONTACT_SECRET), never in the code.
const N8N = "https://rareglobalfood.app.n8n.cloud/webhook";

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
): Promise<{ ok: boolean; saved: number }> {
  // Same engine and switch as the Collection Approvals screen (n8n, shadow or the backend).
  const out = await saveApprovals(
    items.slice(0, 500) as unknown as ApprovalItems,
    approvedBy.slice(0, 80),
    origin,
  );
  return { ok: true, saved: out.saved };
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
  // The n8n contact command is retired once the reminder engine runs the reminders: nothing is started here.
  if ((await switchMode("wave4.reminders")) === "core")
    return {
      reply:
        "Nothing was sent. The reminder engine now sends texts and calls by itself after approval, on its schedule (one text and one call per client per week). Use 'Call again' for a client Grace could not reach.",
    };
  const res = await fetch(`${N8N}/cliq-call-command`, {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
      "x-cliq-secret": await requireSecret("N8N_CONTACT_SECRET"),
    },
    body: JSON.stringify({
      text: (force ? "force\n" : "") + list.join("\n"),
      user_name: requestedBy.slice(0, 80) + " (dashboard)",
      user_id: "",
      user_email: "",
      chat_id: "CT_1424577087845262897_826674771",
      chat_type: "channel",
      chat_title: "Dashboard",
      channel_unique_name: "sales",
      source: "dashboard",
    }),
  });
  const out = (await res.json().catch(() => ({}))) as { reply?: string };
  if (!res.ok) throw new Error(`Starting the contact failed (${res.status})`);
  return { reply: String(out.reply || "") };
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

/**
 * "Call again": ONE call with Grace to this client right now, no text (n8n 23_Call_Now -> 13 voice workflow).
 * n8n re-checks the client (exists, active, valid PH mobile number). Same key as the contact command.
 */
export async function callNow(
  requestedBy: string,
  clientId: string,
  dryRun = false,
): Promise<{ ok: boolean; reply: string }> {
  if ((await switchMode("wave4.reminders")) === "core")
    return callAgainViaCore(requestedBy, clientId);
  const res = await fetch(`${N8N}/call-now`, {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
      "x-cliq-secret": await requireSecret("N8N_CONTACT_SECRET"),
    },
    body: JSON.stringify({
      client_id: clientId,
      requested_by: requestedBy.slice(0, 80) + " (dashboard)",
      dry_run: dryRun,
    }),
  });
  const out = (await res.json().catch(() => ({}))) as { ok?: boolean; reply?: string };
  if (!res.ok) throw new Error(`Starting the call failed (${res.status})`);
  return { ok: out.ok === true, reply: String(out.reply || "") };
}

/**
 * Reminder composer (AI assistant): ONE reminder on one channel to one client, after the AR team edited (or
 * kept) the approved template and confirmed. n8n workflow 25_Dashboard_Reminder forwards it to the channel
 * workflow (05 Email / 07 SMS / 04 Viber with the edited text, 06 WhatsApp approved template), which attaches
 * the statement PDF, logs it and counts it like any reminder. Same key as the contact command.
 */
export async function sendReminderViaN8n(input: {
  requestedBy: string;
  clientId: string;
  channel: string;
  subject: string;
  body: string;
  dryRun?: boolean;
}): Promise<{ ok: boolean; message: string }> {
  if ((await switchMode("wave4.reminders")) === "core")
    return {
      ok: false,
      message:
        "Not sent. One-off messages from the assistant went through the retired n8n flow; the reminder engine now sends reminders on its schedule.",
    };
  const secret = await requireSecret("N8N_CONTACT_SECRET");
  const res = await fetch(`${N8N}/dashboard-reminder`, {
    method: "POST",
    headers: { "Content-Type": "application/json", "x-cliq-secret": secret },
    body: JSON.stringify({
      client_id: input.clientId,
      channel: input.channel,
      subject: input.subject,
      body: input.body,
      requested_by: input.requestedBy,
      dry_run: !!input.dryRun,
    }),
  });
  const out = (await res.json().catch(() => ({}))) as { ok?: boolean; message?: string };
  if (!res.ok && res.status !== 200)
    return { ok: false, message: out.message || `n8n answered ${res.status}` };
  return { ok: !!out.ok, message: String(out.message || (out.ok ? "Sent" : "Not sent")) };
}

/**
 * Escalations and system notifications: status (OPEN / IN_PROGRESS / DONE) and note on the row, saved by
 * n8n 27_Worklist_Update (the same call the Escalations page makes). Returns how many rows were updated.
 */
export async function updateIssueStatus(
  entryId: string,
  status: "OPEN" | "IN_PROGRESS" | "WAITING_FOR_CUSTOMER" | "DONE",
  handledBy: string,
  note: string,
): Promise<number> {
  // Same engine and switch as the Escalations screen (n8n, shadow or the backend). Data only.
  return (await saveIssueStatus({ entryId, status, handledBy, note })).updated;
}

/**
 * History of an escalation or a system notification: the AI's diagnosis, actions taken, status changes and the
 * final resolution, with who and when (n8n 33_Issue_Log or the backend, by the switch). Data only.
 */
export async function logIssueEvent(e: IssueEventIn): Promise<void> {
  await saveIssueEvent(e);
}

/**
 * Recovery actions the AI assistant may run after the user confirms (n8n 34_Recovery_Actions, allow-list,
 * none contacts a client): regenerate a client's statement PDF, refresh one client from Zoho.
 */
export async function runRecoveryAction(
  action: "regenerate_statement_pdf" | "refresh_client_from_zoho",
  clientId: string,
  requestedBy: string,
): Promise<{ ok: boolean; message: string }> {
  const res = await fetch(`${N8N}/recovery-action`, {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
      "x-cliq-secret": await requireSecret("N8N_CONTACT_SECRET"),
    },
    body: JSON.stringify({ action, client_id: clientId, requested_by: requestedBy.slice(0, 80) }),
  });
  const out = (await res.json().catch(() => ({}))) as { ok?: boolean; message?: string };
  if (!res.ok) return { ok: false, message: out.message || `n8n answered ${res.status}` };
  return { ok: out.ok === true, message: String(out.message || (out.ok ? "Done" : "Not done")) };
}
