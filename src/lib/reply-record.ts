import { coreFetch } from "@/lib/core-client";
import { companyKey } from "@/lib/client-activity";
import { fetchAllDataTableRows } from "@/lib/n8n-datatable";

// AR replies: they may go only to a phone or email on file for a client (email may also go to our own
// @rareglobalfood.com addresses), and each one sent is recorded in that client's conversation with who sent it.

const CLIENTS = "rJpqXxmxhqJnlLrJ";
const INTERNAL = "@rareglobalfood.com";
type Row = Record<string, unknown>;

const last10 = (v: unknown) =>
  String(v ?? "")
    .replace(/\D/g, "")
    .slice(-10);
const phonesOf = (r: Row) =>
  String(r["phone"] ?? "")
    .split(/[,;/]|\s{2,}/)
    .map(last10)
    .filter((p) => p.length === 10);
const emailsOf = (r: Row) =>
  String(r["email"] ?? "")
    .toLowerCase()
    .split(/[,;\s]+/)
    .filter((e) => e.includes("@"));

/** Which client a reply is going to. `client_id: ""` means allowed but not tied to one client (a phone two companies
 * share with no client named, or an email only to our own people), so it is sent but not recorded. */
export async function findRecipientClient(input: {
  clientId?: string | undefined;
  phone?: string;
  emails?: string[];
}): Promise<{ client_id: string } | { error: string }> {
  const rows = await fetchAllDataTableRows<Row>(CLIENTS);
  const key = input.clientId ? companyKey(input.clientId) : "";
  const pool = key ? rows.filter((r) => companyKey(r["client_id"]) === key) : rows;
  const owner = (matches: Row[]) => {
    const companies = new Set(matches.map((r) => companyKey(r["client_id"])));
    if (input.clientId) return input.clientId;
    return companies.size === 1 ? String(matches[0]!["client_id"]) : "";
  };

  if (input.phone !== undefined) {
    const p = last10(input.phone);
    const matches = p.length === 10 ? pool.filter((r) => phonesOf(r).includes(p)) : [];
    if (!matches.length) return { error: "This number is not on file for the client." };
    return { client_id: owner(matches) };
  }

  const addresses = (input.emails ?? []).map((e) => e.trim().toLowerCase()).filter(Boolean);
  if (!addresses.length) return { error: "No recipient." };
  const outside = addresses.filter((a) => !a.endsWith(INTERNAL));
  const matches = pool.filter((r) => emailsOf(r).some((e) => outside.includes(e)));
  const onFile = new Set(matches.flatMap(emailsOf));
  const stranger = outside.find((a) => !onFile.has(a));
  if (stranger) return { error: `${stranger} is not on file for the client.` };
  if (!outside.length) return { client_id: input.clientId ?? "" };
  if (new Set(matches.map((r) => companyKey(r["client_id"]))).size > 1)
    return { error: "These addresses belong to different clients." };
  return { client_id: owner(matches) };
}

/** Record a sent AR reply in the client's conversation; marks the AI draft it came from as sent. Never throws. */
export async function recordArReply(r: {
  client_id: string;
  channel: "email" | "sms" | "viber" | "whatsapp";
  text: string;
  subject?: string | undefined;
  external_id?: string | undefined;
  files?: string[] | undefined;
  sent_by: string;
  draft_id?: number | undefined;
}): Promise<void> {
  const actor = r.sent_by || "AR";
  try {
    if (r.client_id) {
      const files = r.files?.length ? `\n\n[Attached: ${r.files.join(", ")}]` : "";
      const res = await coreFetch(`/v1/clients/${encodeURIComponent(r.client_id)}/messages`, {
        method: "POST",
        actor,
        timeoutMs: 10_000,
        body: {
          channel: r.channel,
          direction: "out",
          subject: r.subject ?? "",
          body: r.text + files,
          ...(r.external_id ? { external_id: r.external_id } : {}),
          source: "ar",
          author: "ar",
          sent_by: r.sent_by,
        },
      });
      if (!res.ok) console.warn("[reply-record] backend did not record the reply:", res.status);
    }
    if (r.draft_id) {
      await coreFetch(`/v1/agent/drafts/${r.draft_id}/review`, {
        method: "POST",
        actor,
        timeoutMs: 10_000,
        body: { status: "sent" },
      });
    }
  } catch (err) {
    console.warn("[reply-record] could not record the reply:", String(err).slice(0, 160));
  }
}

/** The recording fields a send route reads from its request body. */
export function replyMeta(body: Record<string, unknown>) {
  const draft = Number(body["draft_id"]);
  return {
    clientId: typeof body["clientId"] === "string" ? body["clientId"] : undefined,
    sentBy: String(body["sent_by"] ?? "").slice(0, 80),
    draftId: Number.isInteger(draft) && draft > 0 ? draft : undefined,
  };
}

export const forbidden = (error: string) =>
  new Response(JSON.stringify({ error }), {
    status: 403,
    headers: { "Content-Type": "application/json" },
  });
