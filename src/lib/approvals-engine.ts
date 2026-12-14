// SERVER-ONLY. Saves Collection Approvals in the backend. Used by the Collection Approvals screen AND the AI
// assistant, so both always save the same way.
import { coreFetch } from "@/lib/core-client";

export type ApprovalItems = Record<string, unknown>[];

/** Where an approval came from, shown with its batch report. */
export interface ApprovalOrigin {
  source: "dashboard" | "assistant" | "assistant_list";
  note?: string;
}

export async function saveApprovals(
  items: ApprovalItems,
  who: string,
  origin: ApprovalOrigin = { source: "dashboard" },
): Promise<{ saved: number; handledBy: "core"; warnings: string[] }> {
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
  if (!res.ok || !out.ok)
    throw new Error(
      `backend approval failed (${res.status}): ${JSON.stringify(out.detail ?? out).slice(0, 200)}`,
    );
  return { saved: out.saved ?? items.length, handledBy: "core", warnings: out.warnings ?? [] };
}
