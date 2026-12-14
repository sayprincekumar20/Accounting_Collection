// SERVER-ONLY. Saves one line of the assistant audit log / browser error reports in the backend. Every assistant action
// and every browser error report goes through here. DATA ONLY: nothing here sends a message or places a call.
import { coreFetch } from "@/lib/core-client";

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

export async function saveDashboardLog(row: DashboardLogRow): Promise<{ handledBy: "core" }> {
  const res = await coreFetch("/v1/dashboard-log", {
    method: "POST",
    actor: nameFor(row),
    body: row,
    timeoutMs: 8_000,
  });
  if (!res.ok) throw new Error(`backend dashboard-log failed (${res.status})`);
  return { handledBy: "core" };
}
