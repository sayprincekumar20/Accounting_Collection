// What is still active: an open promise to pay, an open hold, an unresolved escalation. Cancelled, kept and broken
// promises and resolved escalations stay in the history but never light a badge or a count.
type P = { status?: string | null | undefined; reason?: string | null | undefined };
const st = (v: unknown) =>
  String(v ?? "")
    .trim()
    .toLowerCase();
const HOLDS = new Set([
  "investigation_hold",
  "client_unavailable",
  "business_closed_pending_review",
]);

/** Old n8n rows carry no status: they count as open. */
const open = (p: P) => st(p.status) === "" || st(p.status) === "open";

export function isHold(p: P): boolean {
  return open(p) && HOLDS.has(st(p.reason));
}

export function isActivePromise(p: P): boolean {
  return open(p) && !HOLDS.has(st(p.reason));
}

export function isActiveEscalation(e: { status?: string | null | undefined }): boolean {
  const s = st(e.status);
  return s !== "done" && s !== "resolved";
}

/** A promise to pay that was made and not cancelled (open, kept or broken): history counts it, a hold never. */
export function isPromiseToPay(p: P): boolean {
  return st(p.status) !== "cancelled" && !HOLDS.has(st(p.reason));
}

/** An open promise to pay or an open hold: what a conversation badge shows. */
export function isOpenPromiseOrHold(p: unknown): boolean {
  const r = (p ?? {}) as P;
  return isActivePromise(r) || isHold(r);
}
