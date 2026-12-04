// SERVER-ONLY. Saves one line of the assistant audit log / browser error reports through the engine chosen by the
// switch "wave1.logs": n8n (workflow 24_Dashboard_Log as today), shadow (n8n + a dry run in the backend) or core
// (the backend). Every assistant action and every browser error report goes through here. DATA ONLY: nothing here
// sends a message or places a call.
import { requireSecret } from "@/lib/env";
import { coreFetch, switchMode } from "@/lib/core-client";

const N8N_WEBHOOK = "https://rareglobalfood.app.n8n.cloud/webhook/dashboard-log";
const SWITCH = "wave1.logs";

export interface DashboardLogRow {
  timestamp: string;
  user_name: string;
  session_id: string;
  page: string;
  action_id: string;
  kind: string;
  args: string;
  status: string;
  result_summary: string;
}

const nameFor = (row: DashboardLogRow) => (row.user_name.trim() || "dashboard").slice(0, 80);

/** True when the backend stored the line. False when it cannot take it (down, or its switch is not on core). */
async function viaCore(row: DashboardLogRow): Promise<boolean> {
  let res: Response;
  try {
    res = await coreFetch("/v1/dashboard-log", {
      method: "POST",
      actor: nameFor(row),
      body: row,
      timeoutMs: 8_000,
    });
  } catch (err) {
    console.warn("[logs] backend unreachable, using n8n:", String(err).slice(0, 120));
    return false;
  }
  if (res.ok) return true;
  if (res.status === 409 || res.status === 503) return false;
  const out = (await res.json().catch(() => ({}))) as { detail?: { saved_in_backend?: boolean } };
  // Stored in the backend but not copied to n8n's table: the line exists, so it is not logged twice.
  if (res.status === 502 && out.detail?.saved_in_backend === true) return true;
  throw new Error(`backend dashboard-log failed (${res.status})`);
}

export async function saveDashboardLog(
  row: DashboardLogRow,
): Promise<{ handledBy: "n8n" | "core" }> {
  const mode = await switchMode(SWITCH);
  if (mode === "core" && (await viaCore(row))) return { handledBy: "core" };
  const res = await fetch(N8N_WEBHOOK, {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
      "x-cliq-secret": await requireSecret("N8N_CONTACT_SECRET"),
    },
    body: JSON.stringify(row),
  });
  if (!res.ok) throw new Error(`audit log webhook failed (${res.status})`);
  if (mode === "shadow") {
    // The backend works out the line and stores nothing; errors never matter.
    void coreFetch("/v1/dashboard-log", {
      method: "POST",
      actor: nameFor(row),
      body: { ...row, dry_run: true },
      timeoutMs: 8_000,
    }).catch((err) => console.warn("[logs] shadow run failed:", String(err).slice(0, 120)));
  }
  return { handledBy: "n8n" };
}
