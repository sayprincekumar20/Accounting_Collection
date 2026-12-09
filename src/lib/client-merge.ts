// Clients for every page: built from Zoho by the backend, plus the few fields that only n8n keeps (promise holds,
// AR hand-off, statement links, last message markers). Pure: unit-tested in tests/client-merge.test.ts.
type Row = Record<string, unknown>;

/** Fields n8n writes about a client (not available from Zoho): copied from n8n's row when there is one. */
export const N8N_OWNED = [
  "id",
  "followup_sent_date",
  "promise_suppressed_until",
  "suppression_reason",
  "ar_handoff_until",
  "statement_token",
  "pdf_file_id",
  "pdf_export_url",
  "pdf_generated_date",
  "ai_flag_note",
  "last_processed_message_id",
  "last_viber_message_id",
  "last_wa_message_id",
  "excluded_invoices_data",
] as const;

const s = (v: unknown) => (v == null ? "" : String(v));
const companyOf = (id: unknown) => s(id).split("___")[0]!.trim().toLowerCase();

export function mergeClientRows(zoho: Row[], n8n: Row[]): Row[] {
  const exact = new Map<string, Row>();
  const byCompany = new Map<string, Row[]>();
  for (const r of n8n) {
    if (s(r["status"]).toUpperCase() === "INACTIVE") continue;
    exact.set(s(r["client_id"]), r);
    const k = companyOf(r["client_id"]);
    byCompany.set(k, [...(byCompany.get(k) ?? []), r]);
  }
  return zoho.map((z) => {
    const mine =
      exact.get(s(z["client_id"])) ?? (byCompany.get(companyOf(z["client_id"])) ?? [])[0];
    if (!mine) return z;
    const out: Row = { ...z };
    for (const f of N8N_OWNED) if (mine[f] != null && mine[f] !== "") out[f] = mine[f];
    return out;
  });
}

/** Approvals from the backend (they carry `invoice_plan`) joined with n8n's rows: one row per company, the newest
 * approval winning. The backend's `excluded_invoices` list is turned into the JSON text n8n's table uses. */
export function mergeApprovalRows(mine: Row[], n8n: Row[]): Row[] {
  const ms = (v: unknown) => new Date(s(v)).getTime() || 0;
  const best = new Map<string, Row>();
  for (const r of n8n) best.set(s(r["company_key"]) || companyOf(r["client_id"]), r);
  for (const a of mine) {
    const key = s(a["company_key"]) || companyOf(a["client_id"]);
    const row: Row = {
      ...a,
      excluded_invoices: Array.isArray(a["excluded_invoices"])
        ? JSON.stringify(a["excluded_invoices"])
        : (a["excluded_invoices"] ?? ""),
    };
    const other = best.get(key);
    if (!other || ms(a["approved_at"]) >= ms(other["approved_at"])) best.set(key, row);
  }
  return [...best.values()];
}
