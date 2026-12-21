// 5+ branches (Prince, 21 Dec 2026): branches with "Bill to parent" ticked in Zoho count together under their parent,
// whatever contact they use; the others count only within their own client row (parent x contact). A row with billed
// branches counts all of its parent's billed branches plus its own others. Inactive rows are skipped; rows without
// bill_to_parent_ids (older data) count per row. Same rule as core/app/domain/groups.py branch_counts.

export const MIN_BRANCHES = 5;

type Row = Record<string, unknown>;
const s = (v: unknown) => (v == null ? "" : String(v));
const ids = (v: unknown) =>
  new Set((Array.isArray(v) ? v.map(s) : s(v).split(",")).map((x) => x.trim()).filter(Boolean));
const parentKey = (c: Row) =>
  s(c["parent_name"] || c["client_name"])
    .trim()
    .toLowerCase();
const inactive = (c: Row) => s(c["status"]).toUpperCase() === "INACTIVE";

/** client_id -> number of branches that decides 5+. */
export function branchCounts(rows: Row[]): Map<string, number> {
  const billedByParent = new Map<string, Set<string>>();
  for (const c of rows) {
    if (inactive(c)) continue;
    const set = billedByParent.get(parentKey(c)) ?? new Set<string>();
    for (const id of ids(c["bill_to_parent_ids"])) set.add(id);
    billedByParent.set(parentKey(c), set);
  }
  const out = new Map<string, number>();
  for (const c of rows) {
    if (inactive(c)) continue;
    const own = ids(c["branch_customer_ids"]);
    const billed = ids(c["bill_to_parent_ids"]);
    if (billed.size) for (const id of billedByParent.get(parentKey(c)) ?? []) own.add(id);
    out.set(s(c["client_id"]), own.size);
  }
  return out;
}
