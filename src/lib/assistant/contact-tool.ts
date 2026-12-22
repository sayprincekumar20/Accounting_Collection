// AI assistant: text or call ONE client now, for the AR user (Prince, 22 Dec 2026). The same backend path as
// Clients -> Contact, so every guard stays on (kill switch, live-sending switch, paused channels, open promise or
// escalation warnings) and it is recorded with the user's name. Rules of its own:
//  - nothing goes out before the user presses Confirm on a card the SERVER wrote (who, number, amount, warnings);
//  - a card works once, for 15 minutes: an old card in the saved history sends nothing;
//  - a name that fits several clients is asked back, never guessed;
//  - a 5+ branch account must be unlocked for this week first (approve_clients with allow_multibranch).
import { z } from "zod";
import { MIN_BRANCHES } from "@/lib/branch-count";
import { companyKey } from "@/lib/client-activity";
import { coreFetch } from "@/lib/core-client";
import { ActionRefused, registerAction, SERVER_FIELD } from "./registry";
import { loadCore } from "./tools";

type Row = Record<string, unknown>;
const s = (v: unknown) => (v == null ? "" : String(v));
const yes = (v: unknown) => v === true || s(v) === "true";
const peso = (v: number) =>
  "PHP " + v.toLocaleString("en-PH", { minimumFractionDigits: 2, maximumFractionDigits: 2 });

const CARD_MINUTES = 15;
const CHANNEL = {
  call: { core: "voice", label: "call" },
  sms: { core: "sms", label: "SMS" },
  viber: { core: "viber", label: "Viber message" },
  whatsapp: { core: "whatsapp", label: "WhatsApp message" },
  email: { core: "email", label: "email" },
} as const;

interface ManualPreview {
  contact_person?: string;
  phone?: string;
  email?: string;
  total: number;
  invoices: { number: string; balance: number; status: string }[];
  warnings: { kind: string; text: string }[];
}

/** The one client this name means; several or none is the user's to settle. */
export function oneClient(active: Row[], ref: string): Row {
  const r = ref.trim().toLowerCase();
  const name = (c: Row) => s(c["client_name"]).trim().toLowerCase();
  const byId = active.filter((c) => s(c["client_id"]).toLowerCase() === r);
  const exact = byId.length ? byId : active.filter((c) => name(c) === r);
  const part = exact.length ? exact : active.filter((c) => name(c).includes(r));
  const found = part.length
    ? part
    : active.filter((c) => s(c["branches_data"]).toLowerCase().includes(r));
  if (!found.length)
    throw new ActionRefused(`No client with an open balance matches "${ref}". Ask for the name.`);
  if (found.length > 1)
    throw new ActionRefused(
      `${found.length} clients match "${ref}": ${found
        .slice(0, 8)
        .map((c) => `${s(c["client_name"])} (${s(c["contact_person"]) || s(c["client_id"])})`)
        .join(
          "; ",
        )}${found.length > 8 ? "; ..." : ""}. Ask the user which one, then use its full name or id.`,
    );
  return found[0]!;
}

const noSales = (c: Row) => c["sales_team"] === false || s(c["sales_team"]) === "false";

/** The number or email this channel uses; refuses when the client has none. */
function reachAt(
  c: { phone?: unknown; email?: unknown },
  channel: keyof typeof CHANNEL,
  name: string,
): string {
  const to = s(channel === "email" ? c.email : c.phone).trim();
  if (to) return to;
  throw new ActionRefused(
    `${name} has no ${channel === "email" ? "email address" : "mobile number"}. It must be added in Zoho (see Contacts to fix).`,
  );
}

/** Refuses a 5+ branch account that Accounting has not unlocked for this week. */
function checkLock(c: Row, core: Awaited<ReturnType<typeof loadCore>>): void {
  const n = core.branchCount(c);
  if (n < MIN_BRANCHES) return;
  const a = core.approved.get(companyKey(c["client_id"]));
  if (a && yes(a["allow_multibranch"])) return;
  const name = s(c["client_name"]);
  throw new ActionRefused(
    `${name} is locked: it has ${n} branches, and accounts with ${MIN_BRANCHES} or more get a PDF statement only (no text, no call). ` +
      (noSales(c)
        ? "Its owner is not in the Sales Team, so it cannot be approved or unlocked here. Explain this to the user."
        : `Explain this rule, then offer to unlock it for this week: call approve_clients with clients=["${s(c["client_id"])}"], approve=true, allow_multibranch=true. After the user confirms the unlock, call contact_client_now again.`),
  );
}

async function core<T>(path: string, body: unknown, actor: string, timeoutMs: number): Promise<T> {
  const res = await coreFetch(path, { method: "POST", body, actor, timeoutMs });
  const j = (await res.json().catch(() => ({}))) as { detail?: unknown };
  if (res.ok) return j as T;
  const d = j.detail as { message?: string } | string | undefined;
  throw new ActionRefused(
    (typeof d === "object" ? d?.message : d) ||
      `The backend answered ${res.status}. Nothing was sent.`,
  );
}
const base = (c: Row) => `/v1/clients/${encodeURIComponent(s(c["client_id"]))}/manual-contact`;

// Cards already used (per server process; the 15 minutes cover a restart).
const used = new Map<string, number>();
function spendCard(id: string, preparedAt: string): void {
  const now = Date.now();
  const age = now - (new Date(preparedAt).getTime() || 0);
  if (age > CARD_MINUTES * 60_000 || age < -60_000)
    throw new ActionRefused(
      "This confirmation expired. Nothing was sent. Ask again for a new one.",
    );
  for (const [k, t] of used) if (now - t > 2 * CARD_MINUTES * 60_000) used.delete(k);
  if (used.has(id))
    throw new ActionRefused("This confirmation was already used. Nothing more was sent.");
  used.set(id, now);
}

registerAction({
  id: "contact_client_now",
  description:
    "Contact ONE client right now for the user: Grace calls them (channel=call), or a reminder with the statement PDF goes by sms, viber, whatsapp or email. Any client with an open balance; it is extra to the weekly run and needs no weekly approval. Use it when the user asks to call, text, message, email or remind a client. If the channel is not said, ask. Accounts with 5+ branches are locked until unlocked with approve_clients (allow_multibranch=true): when refused, explain why and offer the unlock.",
  kind: "write",
  permission: "ar",
  needsConfirmation: true,
  params: z.object({
    client: z.string().min(2).max(300).describe("client name or id"),
    channel: z.enum(["call", "sms", "viber", "whatsapp", "email"]),
    overdue_only: z
      .boolean()
      .optional()
      .describe("true = only the overdue invoices; default: every open invoice"),
    excluded_invoices: z.array(z.string()).max(2000).optional().describe(SERVER_FIELD),
    confirmed_warnings: z.array(z.string()).max(20).optional().describe(SERVER_FIELD),
    total: z.number().optional().describe(SERVER_FIELD),
    card_id: z.string().max(60).optional().describe(SERVER_FIELD),
    card_at: z.string().max(40).optional().describe(SERVER_FIELD),
  }),
  preview: async (a, ctx) => {
    const data = await loadCore();
    const c = oneClient(data.active, a.client);
    reachAt(c, a.channel, s(c["client_name"])); // before the lock: no point unlocking a client we cannot reach
    checkLock(c, data);
    const ch = CHANNEL[a.channel];
    const read = (excluded: string[]) =>
      core<ManualPreview>(
        `${base(c)}/preview`,
        { excluded_invoices: excluded },
        ctx.userName,
        30_000,
      );
    let p = await read([]);
    const excluded = a.overdue_only
      ? p.invoices.filter((i) => i.status !== "OVERDUE").map((i) => i.number)
      : [];
    if (excluded.length) p = await read(excluded);
    const count = p.invoices.length - excluded.length;
    const name = s(c["client_name"]);
    if (count < 1)
      throw new ActionRefused(`${name} has no ${a.overdue_only ? "overdue" : "open"} invoice.`);
    const to = reachAt(p, a.channel, name);
    const approved = data.approved.has(companyKey(c["client_id"]));
    const notes = [
      ...p.warnings.map((w) => `Warning: ${w.text}`),
      yes(c["internal_account"]) ? "Note: this is an internal Rare account." : "",
      noSales(c)
        ? "Note: owner not in the Sales Team, so the weekly run never contacts this client."
        : "",
      approved
        ? "Note: approved for this week, so the weekly run also contacts this client on its planned day."
        : "Note: not approved for this week. This is one extra contact; it does not approve the client.",
    ].filter(Boolean);
    const text = [
      a.channel === "call"
        ? `Grace calls ${name} now`
        : `Send ${name} one ${ch.label} now, with the statement PDF`,
      `To: ${[s(p.contact_person).trim(), to].filter(Boolean).join(", ")}`,
      `About: ${count} ${a.overdue_only ? "overdue" : "open"} invoice${count === 1 ? "" : "s"}, ${peso(p.total)}`,
      ...notes,
    ].join("\n");
    return {
      text,
      args: {
        client: s(c["client_id"]),
        channel: a.channel,
        excluded_invoices: excluded,
        confirmed_warnings: p.warnings.map((w) => w.text),
        total: p.total,
        card_id: crypto.randomUUID(),
        card_at: new Date().toISOString(),
      },
    };
  },
  execute: async (a, ctx) => {
    if (!a.card_id || !a.card_at)
      throw new ActionRefused("Nothing was sent: this needs a confirmation card first. Ask again.");
    const data = await loadCore();
    const c = data.active.find((x) => s(x["client_id"]) === a.client);
    if (!c) throw new ActionRefused("This client has no open balance any more. Nothing was sent.");
    checkLock(c, data);
    const excluded = a.excluded_invoices ?? [];
    const shown = new Set(a.confirmed_warnings ?? []);
    const p = await core<ManualPreview>(
      `${base(c)}/preview`,
      { excluded_invoices: excluded },
      ctx.userName,
      30_000,
    );
    if (Math.abs(p.total - (a.total ?? -1)) > 0.005 || p.warnings.some((w) => !shown.has(w.text)))
      throw new ActionRefused(
        "The client's invoices or warnings changed since the confirmation. Nothing was sent. Ask again to see the new details.",
      );
    spendCard(a.card_id, a.card_at);
    const name = s(c["client_name"]);
    let r: { result?: string; message?: string };
    try {
      r = await core(
        base(c),
        {
          channel: CHANNEL[a.channel].core,
          excluded_invoices: excluded,
          confirm_warnings: p.warnings.length > 0,
        },
        ctx.userName,
        60_000,
      );
    } catch (e) {
      if (e instanceof ActionRefused) throw e;
      // No answer from the backend: the message may be out. Never invite a second one blindly.
      throw new ActionRefused(
        `No answer came back for ${name}: it may have gone out. Check the client's timeline before trying again.`,
      );
    }
    const result = s(r.result);
    const message = s(r.message) || `Result: ${result}`;
    if (!["SENT", "STARTED", "UNKNOWN"].includes(result))
      throw new ActionRefused(`${name}: ${message}`);
    return {
      data: { client: name, channel: a.channel, result, message, recorded_as: ctx.userName },
      ui: { op: "refresh" },
      summary: `contact_client_now: ${a.channel} ${name} ${result}`,
    };
  },
});
