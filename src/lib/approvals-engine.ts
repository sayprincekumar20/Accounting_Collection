// SERVER-ONLY. Saves Collection Approvals in the backend. Used by the Collection Approvals screen AND the AI
// assistant, so both always save the same way.
import { coreFetch } from "@/lib/core-client";
import type { QueueRefresh } from "@/lib/queue-after-approval";
import { clearResponseCache } from "@/lib/response-cache";

export type ApprovalItems = Record<string, unknown>[];

/** Where an approval came from, shown with its batch report. */
export interface ApprovalOrigin {
  source: "dashboard" | "assistant" | "assistant_list";
  note?: string;
}

/** Puts the approval in this week's queue now instead of at the next 5-minute build. The approval is already saved, so a
 * problem here is never an error for AR: the scheduled build does the same work a little later. */
async function refreshQueue(items: ApprovalItems, who: string): Promise<QueueRefresh | null> {
  try {
    const res = await coreFetch("/v1/engine/queue/refresh", {
      method: "POST",
      actor: who,
      body: { client_ids: [...new Set(items.map((i) => String(i["client_id"] ?? "")))] },
      timeoutMs: 20_000,
    });
    if (!res.ok) throw new Error(`backend answered ${res.status}`);
    const out = (await res.json()) as Partial<QueueRefresh>;
    if (!Array.isArray(out.clients)) throw new Error("unexpected answer");
    return { built: out.built === true, why: String(out.why ?? ""), clients: out.clients };
  } catch (err) {
    console.error("[approvals] queue refresh failed:", String(err).slice(0, 160));
    return null;
  } finally {
    clearResponseCache(); // the Queue page's saved copy is from before this approval
  }
}

export async function saveApprovals(
  items: ApprovalItems,
  who: string,
  origin: ApprovalOrigin = { source: "dashboard" },
): Promise<{ saved: number; handledBy: "core"; warnings: string[]; queue: QueueRefresh | null }> {
  const res = await coreFetch("/v1/approvals", {
    method: "POST",
    actor: who,
    body: { items, source: origin.source, note: (origin.note ?? "").slice(0, 300) },
  });
  const out = (await res.json().catch(() => ({}))) as {
    ok?: boolean;
    saved?: number;
    warnings?: string[];
    detail?: unknown;
  };
  // Refreshed also when only the copy to the old tables failed (saved_in_backend): the approval itself is in.
  const savedHere =
    (res.ok && !!out.ok) ||
    (out.detail as { saved_in_backend?: boolean } | undefined)?.saved_in_backend === true;
  const queue = savedHere ? await refreshQueue(items, who) : null;
  if (!res.ok || !out.ok)
    throw new Error(
      `backend approval failed (${res.status}): ${JSON.stringify(out.detail ?? out).slice(0, 200)}`,
    );
  return {
    saved: out.saved ?? items.length,
    handledBy: "core",
    warnings: out.warnings ?? [],
    queue,
  };
}
