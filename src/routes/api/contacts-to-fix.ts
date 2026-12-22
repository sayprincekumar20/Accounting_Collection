import { createFileRoute } from "@tanstack/react-router";
import { fetchAllDataTableRows } from "@/lib/tables";
import { bounceIssue, latestBounces } from "@/lib/contact-bounces";
import { classifyContact, type ContactIssue, type IssueCode } from "@/lib/contact-issues";
import { coreFetch } from "@/lib/core-client";
import { fixByInvoice, fixFor, type EngineFix } from "@/lib/client-list";

/** What the reminder engine found in Zoho; empty when it cannot be asked (the page's own checks still show). */
async function engineFindings(): Promise<EngineFix[]> {
  try {
    const res = await coreFetch("/v1/engine/contacts-to-fix", {
      method: "GET",
      actor: "dashboard",
      timeoutMs: 60_000,
    });
    if (!res.ok) throw new Error(`backend answered ${res.status}`);
    return (((await res.json()) as { items?: EngineFix[] }).items ?? []) as EngineFix[];
  } catch (err) {
    console.error("[contacts-to-fix] engine findings unavailable:", err);
    return [];
  }
}
// An engine finding the page already shows in its own words is not repeated.
const COVERED_BY: Record<string, IssueCode[]> = {
  NO_CONTACT: ["NO_CONTACT", "NO_PERSON"],
  NO_MOBILE: ["NO_MOBILE", "BAD_PHONE", "NO_CONTACT"],
  BOUNCED: ["BOUNCED"],
};

// Clients whose contact details should be corrected in Zoho: each problem (code, short label, details) and
// whether the client can still be reached by email / phone (lib/contact-issues.ts).
const CLIENTS = "rJpqXxmxhqJnlLrJ";
const ESCALATIONS = "ANfkZZDIrDuC4RjK";
const BOUNCES = "mVW2GYHfpumghEeP"; // bounced emails, read from the accounting mailbox by the backend
type Row = Record<string, unknown>;
const s = (v: unknown) => (v == null ? "" : String(v));
const WRONG_PERSON =
  /(wrong (person|recipient|number|contact)|no longer (with|works|connected)|not the right (person|contact)|resigned|left the company|not (our|my) (account|company))/i;

export const Route = createFileRoute("/api/contacts-to-fix")({
  server: {
    handlers: {
      GET: async () => {
        try {
          const [clients, esc, bounceRows, findings] = await Promise.all([
            fetchAllDataTableRows<Row>(CLIENTS),
            fetchAllDataTableRows<Row>(ESCALATIONS).catch(() => [] as Row[]),
            fetchAllDataTableRows<Row>(BOUNCES).catch(() => [] as Row[]),
            engineFindings(),
          ]);
          const byInvoice = fixByInvoice(findings);
          const bounces = latestBounces(bounceRows);
          const since = Date.now() - 45 * 86400000;
          const wrongBy = new Map<string, string>();
          for (const e of esc) {
            const t = new Date(s(e["timestamp"]) || s(e["createdAt"])).getTime() || 0;
            if (t >= since && WRONG_PERSON.test(s(e["reason"])))
              wrongBy.set(s(e["client_id"]), s(e["reason"]).slice(0, 160));
          }
          const items = clients
            .filter((c) => s(c["status"]).toUpperCase() !== "INACTIVE")
            .map((c) => {
              const email = s(c["email"]).trim().toLowerCase();
              const { issues: own, reach } = classifyContact({
                email: s(c["email"]),
                phone: s(c["phone"]),
                contact_person: s(c["contact_person"]),
                bounce: bounceIssue(email, bounces.get(s(c["client_id"]))) || "",
                wrongPerson: wrongBy.get(s(c["client_id"])) || "",
              });
              const issues: ContactIssue[] = [...own];
              const f = fixFor({ invoice_numbers: s(c["invoice_numbers"]) }, byInvoice);
              if (f && !(COVERED_BY[f.code] ?? []).some((code) => own.some((i) => i.code === code)))
                issues.push({
                  code: "ZOHO_SETUP",
                  label: f.label,
                  detail: `${f.chain ? `${f.chain}. ` : ""}${f.how_to_fix}`,
                });
              return {
                client_id: s(c["client_id"]),
                client_name: s(c["client_name"]),
                parent_name: s(c["parent_name"]),
                contact_person: s(c["contact_person"]),
                email: s(c["email"]),
                phone: s(c["phone"]),
                ar_owner: s(c["ar_owner"]),
                sales_person: s(c["sales_person"]),
                balance: Number(c["collection_amount"] || 0),
                issues,
                reach,
              };
            })
            .filter((x) => x.issues.length)
            .sort((a, b) => b.balance - a.balance);
          return new Response(JSON.stringify({ items }), {
            headers: { "Content-Type": "application/json", "Cache-Control": "no-store" },
          });
        } catch (err) {
          console.error("[contacts-to-fix] error:", err);
          return new Response(
            JSON.stringify({ error: "Failed to load", detail: String(err).slice(0, 300) }),
            { status: 500, headers: { "Content-Type": "application/json" } },
          );
        }
      },
    },
  },
});
