// Data issues: what is wrong in the Zoho data itself (not one client's contact). Comes from the backend check
// GET /v1/data-quality. Pure: unit-tested in tests/data-issues.test.ts. Nothing here writes to Zoho.

export interface DataQualityReport {
  duplicate_crm_accounts?: {
    name_key: string;
    accounts: {
      zoho_id: string;
      name: string;
      customer_status: string | null;
      parent_account: string | null;
    }[];
  }[];
  parent_spelling_variants?: { name_key: string; spellings: string[] }[];
  similar_parent_names?: { a: string[]; b: string[] }[];
  parents_split_over_several_contacts?: { parent: string; contacts: string[] }[];
  bad_phone?: { client: string; client_id: string; phone: string; problem: string }[];
  bad_email?: { client: string; client_id: string; email: string; problem: string }[];
  shared_by_unrelated_parents?: { contact: string; parents: string[] }[];
}

export type IssueKind =
  "duplicate" | "spelling" | "lookalike" | "split" | "phone" | "email" | "shared";

export interface DataIssue {
  id: string;
  kind: IssueKind;
  what: string;
  names: string[];
  fix: string;
}

export const KIND_INFO: Record<IssueKind, { label: string; hint: string }> = {
  duplicate: { label: "Duplicate accounts", hint: "The same customer exists twice in Zoho CRM" },
  spelling: {
    label: "Spelling variants",
    hint: "One parent written in more than one way (Corp. / Corporation)",
  },
  lookalike: { label: "Look-alike names", hint: "Two names so close they may be one customer" },
  split: {
    label: "Split parents",
    hint: "One parent reaches several different contacts, so it is reminded more than once",
  },
  phone: {
    label: "Bad phone numbers",
    hint: "Not a valid PH mobile number (too long, or a landline saved as a mobile)",
  },
  email: { label: "Bad emails", hint: "Missing or malformed email address" },
  shared: { label: "Shared contacts", hint: "One phone or email used by unrelated parents" },
};
export const KIND_ORDER: IssueKind[] = [
  "duplicate",
  "spelling",
  "lookalike",
  "split",
  "phone",
  "email",
  "shared",
];

const list = (xs: string[]) => xs.join(" · ");
const FIX: Record<IssueKind, string> = {
  duplicate: "Merge the accounts in Zoho CRM and keep the Active one",
  spelling: "Use one spelling for the parent name on every branch",
  lookalike: "Check whether it is one customer; correct the spelling or merge",
  split: "Set one Accounting contact on the parent account",
  phone: "Correct the Mobile field in Zoho CRM (09XX XXX XXXX)",
  email: "Correct the Email field in Zoho CRM",
  shared: "Confirm whose number or email this is; merge the customers or fix the contact",
};

export function flattenIssues(r: DataQualityReport | undefined): DataIssue[] {
  if (!r) return [];
  const out: DataIssue[] = [];
  for (const d of r.duplicate_crm_accounts ?? [])
    out.push({
      id: `dup-${d.name_key}`,
      kind: "duplicate",
      what: d.accounts
        .map((a) => `${a.name}${a.customer_status ? ` (${a.customer_status})` : ""}`)
        .join("  and  "),
      names: d.accounts.map((a) => a.name),
      fix: FIX.duplicate,
    });
  for (const v of r.parent_spelling_variants ?? [])
    out.push({
      id: `sp-${v.name_key}`,
      kind: "spelling",
      what: list(v.spellings),
      names: v.spellings,
      fix: FIX.spelling,
    });
  for (const [n, p] of (r.similar_parent_names ?? []).entries()) {
    const names = [...p.a, ...p.b];
    out.push({ id: `sim-${n}`, kind: "lookalike", what: list(names), names, fix: FIX.lookalike });
  }
  for (const s of r.parents_split_over_several_contacts ?? [])
    out.push({
      id: `split-${s.parent}`,
      kind: "split",
      what: `${s.parent} reaches ${s.contacts.length} contacts: ${list(s.contacts)}`,
      names: [s.parent],
      fix: FIX.split,
    });
  for (const [n, b] of (r.bad_phone ?? []).entries())
    out.push({
      id: `ph-${n}`,
      kind: "phone",
      what: `${b.client}: ${b.phone} (${b.problem})`,
      names: [b.client],
      fix: FIX.phone,
    });
  for (const [n, b] of (r.bad_email ?? []).entries())
    out.push({
      id: `em-${n}`,
      kind: "email",
      what: `${b.client}: ${b.email} (${b.problem})`,
      names: [b.client],
      fix: FIX.email,
    });
  for (const s of r.shared_by_unrelated_parents ?? [])
    out.push({
      id: `sh-${s.contact}`,
      kind: "shared",
      what: `${s.contact} is used by ${list(s.parents)}`,
      names: s.parents,
      fix: FIX.shared,
    });
  return out;
}

export function countByKind(issues: DataIssue[]): Record<IssueKind, number> {
  const c = Object.fromEntries(KIND_ORDER.map((k) => [k, 0])) as Record<IssueKind, number>;
  for (const i of issues) c[i.kind] += 1;
  return c;
}

export function filterIssues(issues: DataIssue[], kind: IssueKind | "all", q: string): DataIssue[] {
  const s = q.trim().toLowerCase();
  return issues.filter(
    (i) =>
      (kind === "all" || i.kind === kind) &&
      (!s || `${i.what} ${i.names.join(" ")}`.toLowerCase().includes(s)),
  );
}
