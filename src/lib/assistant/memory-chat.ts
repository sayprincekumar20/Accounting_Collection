// SERVER-ONLY. One chat turn with memory (Prince, 22 Dec 2026): the conversation's stored messages, its rolling
// summary, its short-term context (client discussed, working set) and the shared business memory go to the model;
// afterwards the answer and the new context are saved. Old answers are history: current figures always come from
// the tools again.
import type { Msg } from "./chat-loop";
import { buildContext, modelText, type StoredMessage } from "./context-window";
import { memory, type BusinessMemory } from "./memory-store";
import type { AssistantOwner } from "./owner";
import { summarizeConversation } from "./summarize";

const MAX_BUSINESS_CHARS = 4000;

export interface MemoryTurn {
  userSeq: number | null;
  history: Msg[];
  /** Added to the system prompt: business memory, summary, client discussed, what is not shown. */
  systemExtra: string;
  workingSet: { ids: string[]; label: string } | null;
  focusClient: string;
  /** Things the user should know (e.g. the summary could not be updated). */
  warnings: string[];
}

export function businessBlock(items: BusinessMemory[]): string {
  if (!items.length) return "";
  let out = "";
  for (const m of items) {
    const line = `- ${m.title}: ${m.content}\n`;
    if (out.length + line.length > MAX_BUSINESS_CHARS) break;
    out += line;
  }
  return `\nBusiness memory (approved by the admin; company rules and terms, follow them):\n${out}`;
}

/** Load the conversation (creating it on the first message) and build what the model reads. */
export async function openMemoryTurn(opts: {
  owner: AssistantOwner;
  conversationId: string;
  userMessage: { content: string; context?: string } | null;
  limits: { maxMessages: number; tokenBudget: number };
  /** One model call for the summary; null when no model can be asked. */
  ask: ((system: string, user: string) => Promise<string>) | null;
}): Promise<MemoryTurn> {
  const { owner, conversationId: cid } = opts;
  const title = opts.userMessage?.content.trim().replace(/\s+/g, " ").slice(0, 60);
  await memory.ensure(owner, cid, title || undefined);
  let userSeq: number | null = null;
  if (opts.userMessage) {
    const meta = opts.userMessage.context
      ? { context: opts.userMessage.context.slice(0, 20000) }
      : {};
    userSeq = (
      await memory.append(owner, cid, [{ role: "user", content: opts.userMessage.content, meta }])
    ).seqs[0]!;
  }
  const [conv, business] = await Promise.all([
    memory.get(owner, cid),
    memory.business(owner).catch(() => ({ items: [] as BusinessMemory[] })),
  ]);
  const warnings: string[] = [];
  let summary = conv.summary;
  let c = buildContext({
    messages: conv.messages,
    summary,
    ...opts.limits,
    canSummarize: !!opts.ask,
  });
  if (c.toSummarize.length && opts.ask) {
    try {
      const text = await summarizeConversation({
        previous: summary?.content ?? "",
        messages: c.toSummarize,
        ask: opts.ask,
      });
      const through = c.toSummarize.at(-1)!.seq;
      await memory.putSummary(owner, cid, text, through);
      summary = {
        content: text,
        covers_through_seq: through,
        version: (summary?.version ?? 0) + 1,
      };
      c = buildContext({ messages: conv.messages, summary, ...opts.limits });
    } catch (e) {
      console.error("[assistant-memory] summary failed:", e);
      warnings.push("The summary of the earlier messages could not be updated.");
      c = buildContext({ messages: conv.messages, summary, ...opts.limits, canSummarize: false });
    }
  }
  const ctx = conv.context;
  const focusClient = ctx?.focus_client ?? "";
  const ws = ctx?.working_set?.ids?.length
    ? { ids: ctx.working_set.ids.map(String), label: String(ctx.working_set.label ?? "") }
    : null;
  const extra = [
    businessBlock(business.items),
    c.summaryText
      ? `\nSummary of the earlier part of this conversation (history: amounts and statuses in it may be out of date; check current figures with the tools):\n${c.summaryText}`
      : "",
    focusClient
      ? `\nClient discussed earlier in this conversation: ${focusClient}. A follow-up about "this client" or "them" means this client unless the user names another; read its current data with the tools.`
      : "",
    c.note ? `\n${c.note}` : "",
  ].join("");
  return {
    userSeq,
    history: c.history.map((m: StoredMessage) => ({ role: m.role, content: modelText(m) })),
    systemExtra: extra,
    workingSet: ws,
    focusClient,
    warnings,
  };
}

/** The client a tool result is about, if one: becomes the conversation's "client discussed". */
export function focusFromTool(name: string, args: unknown, data: unknown): string {
  const a = (args ?? {}) as Record<string, unknown>;
  const d = (data ?? {}) as Record<string, unknown>;
  if (name === "find_clients") {
    const list = Array.isArray(d["clients"]) ? (d["clients"] as Record<string, unknown>[]) : [];
    return d["matched"] === 1 && list[0] ? String(list[0]["client"] ?? "") : "";
  }
  if (typeof a["client"] !== "string" || !a["client"]) return "";
  if (d["found"] === false || d["ok"] === false) return "";
  return String(d["client"] ?? d["client_name"] ?? a["client"]).slice(0, 200);
}

/** Save the assistant's answer and the conversation's new short-term context. */
export async function rememberTurn(opts: {
  owner: AssistantOwner;
  conversationId: string;
  answer: string;
  meta: Record<string, unknown>;
  focusClient: string;
  workingSet: { ids: string[]; label: string } | null;
  lastTools: { id: string; summary?: string }[];
}): Promise<number> {
  const { seqs } = await memory.append(opts.owner, opts.conversationId, [
    { role: "assistant", content: opts.answer, meta: opts.meta },
  ]);
  await memory.putContext(opts.owner, opts.conversationId, {
    focus_client: opts.focusClient,
    working_set: opts.workingSet ?? {},
    last_tools: opts.lastTools.slice(-10),
  });
  return seqs[0]!;
}
