// Live progress of verifications: the engine reports the stage; the bar creeps forward inside the
// stage (never past the next stage) so it keeps moving while a slow step (OCR, AI) is working.
export interface ProgressItem {
  job_id: string;
  account_id: string;
  account_name: string;
  customer_number: string | null;
  requested_by: string | null;
  source: string;
  stage: string;
  label: string;
  percent: number;
  next_percent: number;
  finished: boolean;
  outcome: "ok" | "no_documents" | "failed" | null;
  documents: number | null;
  started_at: string | null;
  stage_since: string | null;
  review_id: string | null;
  review_number: string | null;
}

const TAU_SECONDS = 25; // how fast the bar approaches the next stage

/** The percentage to show now: the stage's start, easing towards (never reaching) the next stage. */
export function displayPercent(item: ProgressItem, nowMs: number): number {
  if (item.finished) return 100;
  const since = item.stage_since ? Date.parse(item.stage_since) : nowMs;
  const elapsed = Math.max(0, (nowMs - since) / 1000);
  const room = Math.max(0, item.next_percent - 1 - item.percent);
  const eased = room * (1 - Math.exp(-elapsed / TAU_SECONDS));
  return Math.min(99, Math.round(item.percent + eased));
}
