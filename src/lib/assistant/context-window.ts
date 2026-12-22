// The assistant's context window (Prince, 22 Dec 2026): which stored messages the model reads, and which older
// ones are folded into the conversation's rolling summary. Pure, so it is tested without a model.

export interface StoredMessage {
  seq: number;
  role: "user" | "assistant";
  content: string;
  meta?: Record<string, unknown>;
}
export interface StoredSummary {
  content: string;
  covers_through_seq: number;
}

/** About four characters per token: enough to keep the request well inside the model's window. */
export const estimateTokens = (text: string) => Math.ceil(text.length / 4);

const DEFAULTS = { maxMessages: 24, tokenBudget: 12000 };

/** ASSISTANT_HISTORY_MAX_MESSAGES / ASSISTANT_HISTORY_TOKEN_BUDGET, with safe defaults. */
export function memoryLimits(env: Record<string, string | undefined>): {
  maxMessages: number;
  tokenBudget: number;
} {
  const int = (v: string | undefined, d: number, min: number, max: number) => {
    const n = Number.parseInt(String(v ?? ""), 10);
    return Number.isFinite(n) ? Math.min(max, Math.max(min, n)) : d;
  };
  return {
    maxMessages: int(env["ASSISTANT_HISTORY_MAX_MESSAGES"], DEFAULTS.maxMessages, 4, 200),
    tokenBudget: int(env["ASSISTANT_HISTORY_TOKEN_BUDGET"], DEFAULTS.tokenBudget, 1000, 200000),
  };
}

/** The text the model reads for one stored message (a contact list's context travels with its message). */
export const modelText = (m: StoredMessage) => {
  const ctx = typeof m.meta?.["context"] === "string" ? (m.meta["context"] as string) : "";
  return ctx ? `${m.content}\n\n[LIST CONTEXT, not shown to the user]\n${ctx}` : m.content;
};

export function buildContext(opts: {
  messages: StoredMessage[];
  summary: StoredSummary | null;
  maxMessages: number;
  tokenBudget: number;
  /** False when no summary can be made (model unavailable): then the note says what is not shown. */
  canSummarize?: boolean;
}): {
  /** Newest messages, oldest first, within both limits. */
  history: StoredMessage[];
  /** Older messages not yet in the summary: fold them in before answering. */
  toSummarize: StoredMessage[];
  summaryText: string;
  /** Said to the model when older messages are left out without a summary. */
  note: string;
} {
  const sorted = [...opts.messages].sort((a, b) => a.seq - b.seq);
  const kept: StoredMessage[] = [];
  let used = 0;
  for (let i = sorted.length - 1; i >= 0; i--) {
    const m = sorted[i]!;
    const t = estimateTokens(modelText(m));
    // The newest message always goes in (it is the question); the rest only while both limits hold.
    if (kept.length && (kept.length >= opts.maxMessages || used + t > opts.tokenBudget)) break;
    kept.unshift(m);
    used += t;
  }
  const firstKept = kept[0]?.seq ?? Number.POSITIVE_INFINITY;
  const covered = opts.summary?.covers_through_seq ?? 0;
  const older = sorted.filter((m) => m.seq < firstKept);
  const toSummarize = older.filter((m) => m.seq > covered);
  const canSummarize = opts.canSummarize ?? true;
  const notShown = canSummarize ? 0 : toSummarize.length;
  return {
    history: kept,
    toSummarize: canSummarize ? toSummarize : [],
    summaryText: opts.summary?.content ?? "",
    note: notShown
      ? `[${notShown} earlier messages are not shown and are not in the summary. If the question depends on them, ask the user.]`
      : "",
  };
}
