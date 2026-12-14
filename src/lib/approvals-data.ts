// Shared loader for the Collection Approvals list: every active client with unpaid invoices, its contact, amounts,
// invoices and the Accounting team's approval for the current cycle. Used by /api/contact-approvals and the AI
// assistant (home screen, contact lists), so both always show the same numbers and use the same rules.
import { approvalCounts } from "@/lib/cycle";
import { fetchAllDataTableRows } from "@/lib/n8n-datatable";
import { isEmployeeOwner, isJacksonLim, parseEmployeeOwners } from "@/lib/account-class";
import { buildActivity, cycleStart, loadActivityTables } from "@/lib/client-activity";

const CLIENTS = "rJpqXxmxhqJnlLrJ";
const APPROVALS = "3IvKKI4AwrBlDeOo";
type Row = Record<string, unknown>;
const s = (v: unknown) => (v == null ? "" : String(v));
const companyKey = (id: unknown) => s(id).split("___")[0]!.trim().toLowerCase();

/** Invoice numbers the accounting team unticked, as stored on the approval of the company. */
function excludedOf(a: Row | undefined): Set<string> {
  const raw = a?.["excluded_invoices"];
  try {
    const list: unknown = typeof raw === "string" ? JSON.parse(raw || "[]") : raw;
    return new Set(Array.isArray(list) ? list.map((x) => s(x)) : []);
  } catch {
    return new Set();
  }
}

export type InvoiceChoice = { pdf: boolean; text: boolean; call: boolean };

/** What Accounting chose per invoice (PDF statement, text, call), as stored on the approval of the company. */
function planOf(a: Row | undefined): Record<string, InvoiceChoice> {
  const raw = a?.["invoice_plan"];
  const out: Record<string, InvoiceChoice> = {};
  if (raw && typeof raw === "object" && !Array.isArray(raw)) {
    for (const [num, c] of Object.entries(raw as Record<string, Record<string, unknown>>)) {
      out[num] = {
        pdf: c?.["pdf"] === true,
        text: c?.["text"] === true,
        call: c?.["call"] === true,
      };
    }
  }
  return out;
}

export async function loadApprovalItems() {
  const [clients, approvals, activityTables] = await Promise.all([
    fetchAllDataTableRows<Row>(CLIENTS),
    fetchAllDataTableRows<Row>(APPROVALS).catch(() => [] as Row[]),
    loadActivityTables(),
  ]);
  // An approval is valid for ONE reminder week only (Monday 00:00 to Sunday, Manila; a weekend approval counts for the
  // next week): every new week, Accounting approves again.
  const cycle = cycleStart();
  const cycleMs = cycle.getTime();
  const employeeOwners = parseEmployeeOwners(process.env["EMPLOYEE_OWNERS"]);
  const activityFor = buildActivity(...activityTables);
  const ms = (v: unknown) => new Date(s(v)).getTime() || 0;
  const byCompany = new Map(approvals.map((a) => [s(a["company_key"]), a]));
  // 5+ branch rule (same as /call and the weekly run): count the distinct branches of each parent company
  // across all its active rows; such accounts are never texted or called (AR handles them manually).
  const MIN_BRANCHES = 5;
  const parentKey = (c: Row) =>
    s(c["parent_name"] || c["client_name"])
      .trim()
      .toLowerCase();
  const branchesByParent = new Map<string, Set<string>>();
  for (const c of clients) {
    if (s(c["status"]).toUpperCase() === "INACTIVE") continue;
    const set = branchesByParent.get(parentKey(c)) ?? new Set<string>();
    for (const id of s(c["branch_customer_ids"])
      .split(",")
      .map((x) => x.trim())
      .filter(Boolean))
      set.add(id);
    branchesByParent.set(parentKey(c), set);
  }
  const items = clients
    .filter(
      (c) => s(c["status"]).toUpperCase() !== "INACTIVE" && Number(c["collection_amount"] || 0) > 0,
    )
    .map((c) => {
      const unticked = excludedOf(byCompany.get(companyKey(c["client_id"])));
      const invoices: {
        branch: string;
        number: string;
        date: string;
        due: string;
        amount: number;
        balance: number;
        status: string;
        po: string;
        counter: string;
        excluded: boolean;
      }[] = [];
      try {
        for (const b of JSON.parse(s(c["branches_data"]) || "[]")) {
          let inv: Row[] = [];
          try {
            inv = JSON.parse(s(b.invoice_details) || "[]");
          } catch {
            inv = [];
          }
          for (const i of inv) {
            invoices.push({
              branch: s(b.branch_name),
              number: s(i["invoice_number"]),
              date: s(i["invoice_date"]),
              due: s(i["due_date"]),
              amount: Number(i["amount"] || 0),
              balance: Number(i["balance"] || 0),
              status: s(i["status"]).toUpperCase(),
              po: s(i["po_number"]),
              counter: s(i["counter_date"]).slice(0, 10),
              excluded: i["excluded"] === true || unticked.has(s(i["invoice_number"])),
            });
          }
        }
      } catch {
        // keep the row even if its invoice details cannot be read
      }
      const a = byCompany.get(companyKey(c["client_id"]));
      const everApproved = !!(a && (a["approved"] === true || s(a["approved"]) === "true"));
      const approvedThisCycle = everApproved && approvalCounts(ms(a?.["approved_at"]), cycleMs);
      const act = activityFor(s(c["client_id"]));
      const employee =
        c["employee_account"] === true ||
        s(c["employee_account"]) === "true" ||
        isEmployeeOwner(c["ar_owner"], employeeOwners) ||
        isJacksonLim(c["sales_person"]);
      return {
        client_id: s(c["client_id"]),
        client_name: s(c["client_name"]),
        parent_name: s(c["parent_name"]),
        segment: s(c["segment"]),
        sales_person: s(c["sales_person"]),
        ar_owner: s(c["ar_owner"]),
        contact_person: s(c["contact_person"]),
        phone: s(c["phone"]),
        email: s(c["email"]),
        overdue: Number(c["overdue_total"] || 0),
        current: Number(c["current_total"] || 0),
        total: Number(c["collection_amount"] || 0),
        due_date: s(c["due_date"]),
        promise_until: s(c["promise_suppressed_until"]),
        ar_handoff_until: s(c["ar_handoff_until"]),
        refreshed_at: s(c["updatedAt"]),
        pdf_file_id: s(c["pdf_file_id"]),
        pdf_generated_at: s(c["pdf_generated_date"]),
        invoices,
        invoice_plan: planOf(a),
        approved: approvedThisCycle,
        approval_expired: everApproved && !approvedThisCycle,
        text_this_cycle: ms(act.last_text_at) >= cycleMs,
        call_this_cycle: ms(act.last_call_at) >= cycleMs,
        ...act,
        approved_by: a ? s(a["approved_by"]) : "",
        approved_at: a ? s(a["approved_at"]) : "",
        approval_note: a ? s(a["note"]) : "",
        allow_multibranch:
          approvedThisCycle &&
          (a?.["allow_multibranch"] === true || s(a?.["allow_multibranch"]) === "true"),
        // CRM Account Owner in the 'Sales Team' group (set by the weekly / /call refresh); false = never contacted.
        sales_team:
          employee ||
          c["sales_team"] === false ||
          s(c["sales_team"]) === "false" ||
          c["internal_account"] === true || // internal Rare accounts are never contacted, whoever owns them
          s(c["internal_account"]) === "true"
            ? false
            : c["sales_team"] === true || s(c["sales_team"]) === "true"
              ? true
              : null,
        collection_schedule: s(c["collection_schedule"]),
        // Internal Rare account (set by the weekly refresh): shown on Other Accounts with an "Internal" tag.
        internal_account: c["internal_account"] === true || s(c["internal_account"]) === "true",
        // Account Owner is a Rare employee (e.g. MARK YAP, who is also in the Sales Team): treated as internal.
        employee_account: employee,
        credit_terms: s(c["credit_terms"]),
        credit_limit:
          c["credit_limit"] != null && s(c["credit_limit"]) !== ""
            ? Number(c["credit_limit"])
            : null,
        branch_count: branchesByParent.get(parentKey(c))?.size ?? 0,
        multibranch: (branchesByParent.get(parentKey(c))?.size ?? 0) >= MIN_BRANCHES,
      };
    })
    .sort(
      (x, y) =>
        Number(x.approved) - Number(y.approved) || y.overdue - x.overdue || y.total - x.total,
    );
  return { items, cycle_start: cycle.toISOString() };
}

export type ApprovalItem = Awaited<ReturnType<typeof loadApprovalItems>>["items"][number];
