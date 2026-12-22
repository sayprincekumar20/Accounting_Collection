// AI assistant: per-client answers from the reminder engine (statement received, why not contacted), the reply
// drafts waiting for AR, and the Excel download of a report. Read-only; the download runs in the browser.
import { z } from "zod";
import { coreFetch } from "@/lib/core-client";
import { registerAction } from "./registry";
import { findClient, loadCore, queueRowsOf } from "./tools";

type Row = Record<string, unknown>;
const s = (v: unknown) => (v == null ? "" : String(v));

async function core<T>(path: string): Promise<T> {
  const res = await coreFetch(path, { method: "GET", actor: "assistant", timeoutMs: 30_000 });
  if (!res.ok)
    throw new Error(`The reminder engine answered ${res.status} for ${path.split("?")[0]}`);
  return (await res.json()) as T;
}
const companyKey = (id: unknown) => s(id).split("___")[0]!.trim().toLowerCase();
const notFound = (ref: string, tool: string) => ({
  data: { ok: false, message: `No active client matches "${ref}".` },
  summary: `${tool}: client not found`,
});

registerAction({
  id: "client_statement",
  description:
    "The statement PDF a client last RECEIVED (attached to a reminder that was really sent): version, channel, when, how many invoices and the total, with a preview link (give it to the user as a markdown link). Says so when none was received yet.",
  kind: "read",
  permission: "viewer",
  engine: "core",
  needsConfirmation: false,
  params: z.object({ client: z.string().min(2).max(200).describe("client name or id") }),
  execute: async (a) => {
    const { active } = await loadCore();
    const c = findClient(active, a.client);
    if (!c) return notFound(a.client, "client_statement");
    const id = s(c["client_id"]);
    const { items = [] } = await core<{ items?: Row[] }>("/v1/statements/received");
    const st =
      items.find((r) => s(r["client_id"]) === id) ??
      items.find((r) => companyKey(r["client_id"]) === companyKey(id));
    if (!st)
      return {
        data: {
          client: s(c["client_name"]),
          received: false,
          note: "No statement has gone out with a sent reminder yet.",
        },
        summary: `client_statement: ${s(c["client_name"])} none`,
      };
    const invoices = Array.isArray(st["invoice_numbers"]) ? st["invoice_numbers"].length : 0;
    return {
      data: {
        client: s(c["client_name"]),
        received: true,
        version: Number(st["version"]) || 0,
        channel: s(st["channel"]),
        sent_at: s(st["sent_at"]),
        invoices,
        total: Number(st["total"]) || 0,
        preview_url: `/api/statements?file=${s(st["id"])}`,
      },
      summary: `client_statement: ${s(c["client_name"])} v${s(st["version"])}`,
    };
  },
});

const LIMITS = "texts Monday to Friday 09:00-17:00, calls 12:00-18:00 (Manila)";
function explain(row: Row | undefined, kind: "text" | "call"): { status: string; why: string } {
  if (!row)
    return {
      status: "",
      why: `No ${kind} is planned for this client this week (it is not in this week's queue for a ${kind}).`,
    };
  const st = s(row["queue_status"]).toUpperCase();
  const reason = s(row["reason"]);
  const day = s(row["planned_day"]).slice(0, 10);
  const sent = s(row["sent_date"]).slice(0, 10);
  const why: Record<string, string> = {
    WAITING_APPROVAL: "Not approved for this week on Collection Approvals.",
    WAITING_SCHEDULE:
      s(row["reason_code"]) === "NO_DAY_LEFT" || !day
        ? "Approved, but no sending day is left this week (Monday to Friday)."
        : `Approved; waits for its planned day, ${day}.`,
    PENDING: `Ready: goes out in the next sending window (${LIMITS}).`,
    WAITING_QUOTA: "Ready, but today's message limit for the channel is used up: it goes out next.",
    SUPPRESSED: `Paused: ${reason || "an open payment promise or an AR escalation"}.`,
    SKIPPED: `Never contacted: ${reason || "skipped by the rules"}.`,
    STALE: "Retired from this week's queue (the invoices changed or were paid).",
    CALLING: "A call is in progress now.",
    SENT: `Already contacted${sent ? " on " + sent : ""}.`,
    DELIVERED: `Already contacted and delivered${sent ? " on " + sent : ""}.`,
    LOCKED: "Grace's call was answered: done for this week.",
    CALL_NOT_REACHED: `Grace could not reach the client${reason ? " (" + reason + ")" : ""}; AR can press Call again.`,
    FAILED: `Tried but failed${reason ? ": " + reason : ""}.`,
  };
  return { status: st, why: why[st] ?? (reason || st) };
}

registerAction({
  id: "why_not_contacted",
  description:
    "Why a client was (or was not yet) texted or called this week, in plain words: not approved, waiting for its planned day, no day left, paused by a promise or escalation, skipped (internal, 5+ branches, owner not in Sales Team, no contact), daily limit, failed, not reached, or already contacted. Also says whether sending is locked and whether the client has a phone / email.",
  kind: "read",
  permission: "viewer",
  engine: "core",
  needsConfirmation: false,
  params: z.object({ client: z.string().min(2).max(200).describe("client name or id") }),
  execute: async (a) => {
    const { active, queue } = await loadCore();
    const c = findClient(active, a.client);
    if (!c) return notFound(a.client, "why_not_contacted");
    const id = s(c["client_id"]);
    const name = s(c["client_name"]);
    const contact = { phone: !!s(c["phone"]).trim(), email: !!s(c["email"]).trim() };
    const yes = (v: unknown) => v === true || s(v) === "true";
    const never = yes(c["internal_account"])
      ? "an internal Rare account"
      : yes(c["employee_account"])
        ? "an account owned by a Rare employee"
        : c["sales_team"] === false || s(c["sales_team"]) === "false"
          ? "an account whose owner is not in the Sales Team"
          : "";
    if (never)
      return {
        data: {
          client: name,
          answer: `Never contacted: ${never} (listed on Other accounts).`,
          contact,
        },
        summary: `why_not_contacted: ${name} never`,
      };
    const mine = queueRowsOf(queue, id);
    const text = mine.find((q) => s(q["kind"]).toUpperCase() !== "CALL");
    const call = mine.find((q) => s(q["kind"]).toUpperCase() === "CALL");
    const status = await core<{ blocked?: boolean; blocked_by?: string[] }>(
      "/v1/engine/status",
    ).catch(() => null);
    // Unknown when the engine could not be asked: never report "not locked" without checking.
    const locked = status ? status.blocked_by?.includes("OUTBOUND_LOCKED") === true : null;
    return {
      data: {
        client: name,
        text: explain(text, "text"),
        call: explain(call, "call"),
        contact,
        sending_locked: locked,
        note:
          locked === null
            ? "Could not check whether sending is locked (the reminder engine did not answer)."
            : locked
              ? "Sending is locked (OUTBOUND_ENABLED=false): nothing goes out until it is unlocked."
              : !contact.phone && !contact.email
                ? "The client has no phone and no email in Zoho: fix it on Contacts to fix."
                : undefined,
      },
      summary: `why_not_contacted: ${name}`,
    };
  },
});

const CHANNEL_PAGE: Record<string, string> = {
  sms: "/sms",
  viber: "/viber",
  whatsapp: "/whatsapp",
  email: "/email",
};

registerAction({
  id: "reply_drafts",
  description:
    "Replies the AI reply agent drafted to client messages that wait for AR review (nothing was sent). Without `id`: the list (client, channel, what the client wrote, the drafted answer, when). With `id`: that draft in full, and the client's conversation page opens.",
  kind: "read",
  permission: "viewer",
  engine: "core",
  needsConfirmation: false,
  params: z.object({
    id: z.number().int().min(1).optional().describe("open this draft"),
    client: z.string().max(200).optional().describe("only this client's drafts"),
  }),
  execute: async (a) => {
    const [{ drafts = [] }, { active }] = await Promise.all([
      core<{ drafts?: Row[] }>("/v1/agent/drafts?status=draft&limit=200"),
      loadCore(),
    ]);
    const nameOf = (cid: unknown) =>
      s(active.find((c) => s(c["client_id"]) === s(cid))?.["client_name"]) ||
      s(cid).split("___")[0]!;
    if (a.id) {
      const d = drafts.find((x) => Number(x["id"]) === a.id);
      if (!d)
        return {
          data: { ok: false, message: `Draft ${a.id} is not waiting for review.` },
          summary: "reply_drafts: not found",
        };
      const client = nameOf(d["client_id"]);
      const page = CHANNEL_PAGE[s(d["channel"]).toLowerCase()];
      return {
        data: {
          id: a.id,
          client,
          channel: s(d["channel"]).toUpperCase(),
          client_message: s(d["inbound_text"]),
          draft_reply: s(d["reply_text"]),
          summary: s(d["summary"]),
          checks: s(d["guard_notes"]),
          created_at: s(d["created_at"]),
        },
        ...(page ? { ui: { op: "navigate" as const, to: page, search: { q: client } } } : {}),
        summary: `reply_drafts: opened ${a.id}`,
      };
    }
    const want = a.client ? findClient(active, a.client) : undefined;
    const list = drafts.filter((d) => !want || s(d["client_id"]) === s(want["client_id"]));
    return {
      data: {
        waiting: list.length,
        drafts: list.slice(0, 25).map((d) => ({
          id: Number(d["id"]),
          client: nameOf(d["client_id"]),
          channel: s(d["channel"]).toUpperCase(),
          client_message: s(d["inbound_text"]).slice(0, 200),
          draft_reply: s(d["reply_text"]).slice(0, 200),
          created_at: s(d["created_at"]),
        })),
      },
      summary: `reply_drafts: ${list.length} waiting`,
    };
  },
});

registerAction({
  id: "download_report",
  description:
    "Download the daily or weekly report as an Excel file in the user's browser (same file as Reports > Daily and weekly). `date` = the day, or any day of the week; default today.",
  kind: "ui",
  permission: "viewer",
  engine: "core",
  needsConfirmation: false,
  params: z.object({
    period: z.enum(["daily", "weekly"]),
    date: z
      .string()
      .regex(/^\d{4}-\d{2}-\d{2}$/)
      .optional(),
  }),
  execute: async (a) => {
    const date = a.date ?? new Date(Date.now() + 8 * 3600000).toISOString().slice(0, 10);
    return {
      data: { ok: true, note: "The Excel file is downloading in the browser." },
      ui: { op: "download_report", kind: a.period, date },
      summary: `download_report: ${a.period} ${date}`,
    };
  },
});

export const CLIENT_ENGINE_TOOLS_READY = true;
