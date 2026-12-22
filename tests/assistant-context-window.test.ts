// Context window of the assistant: what history the model gets, and when older messages are folded into a summary.
import { describe, expect, it } from "vitest";
import {
  buildContext,
  estimateTokens,
  memoryLimits,
  type StoredMessage,
} from "../src/lib/assistant/context-window";

const msg = (
  seq: number,
  chars = 40,
  role: "user" | "assistant" = seq % 2 ? "user" : "assistant",
) => ({ seq, role, content: `m${seq} `.padEnd(chars, "x") }) as StoredMessage;

describe("context window", () => {
  it("estimates tokens as about four characters each", () => {
    expect(estimateTokens("x".repeat(400))).toBe(100);
  });

  it("a short conversation goes to the model whole, with no summary needed", () => {
    const c = buildContext({
      messages: [msg(1), msg(2), msg(3)],
      summary: null,
      maxMessages: 24,
      tokenBudget: 8000,
    });
    expect(c.history.map((m) => m.content.slice(0, 2))).toEqual(["m1", "m2", "m3"]);
    expect(c.toSummarize).toEqual([]);
    expect(c.note).toBe("");
  });

  it("keeps the newest messages within the message limit and folds the older ones into the summary", () => {
    const messages = Array.from({ length: 30 }, (_, i) => msg(i + 1));
    const c = buildContext({ messages, summary: null, maxMessages: 10, tokenBudget: 8000 });
    expect(c.history).toHaveLength(10);
    expect(c.history[0]!.content.startsWith("m21")).toBe(true);
    expect(c.toSummarize.map((m) => m.seq)).toEqual(Array.from({ length: 20 }, (_, i) => i + 1));
  });

  it("respects the token budget as well as the message count", () => {
    const messages = Array.from({ length: 6 }, (_, i) => msg(i + 1, 4000)); // ~1000 tokens each
    const c = buildContext({ messages, summary: null, maxMessages: 24, tokenBudget: 2500 });
    expect(c.history.map((m) => m.seq)).toEqual([5, 6]);
    expect(c.toSummarize.map((m) => m.seq)).toEqual([1, 2, 3, 4]);
  });

  it("does not summarise again what the summary already covers", () => {
    const messages = Array.from({ length: 30 }, (_, i) => msg(i + 1));
    const c = buildContext({
      messages,
      summary: { content: "Earlier: Acme disputed invoice 29092.", covers_through_seq: 20 },
      maxMessages: 10,
      tokenBudget: 8000,
    });
    expect(c.toSummarize).toEqual([]);
    expect(c.summaryText).toContain("Acme disputed invoice 29092");
  });

  it("never drops older messages silently: without a summary it says how many are not shown", () => {
    const messages = Array.from({ length: 30 }, (_, i) => msg(i + 1));
    const c = buildContext({
      messages,
      summary: null,
      maxMessages: 10,
      tokenBudget: 8000,
      canSummarize: false,
    });
    expect(c.note).toMatch(/20 earlier messages are not shown/);
  });

  it("keeps the latest user message even when it alone is over the budget", () => {
    const c = buildContext({
      messages: [msg(1, 40000, "user")],
      summary: null,
      maxMessages: 24,
      tokenBudget: 1000,
    });
    expect(c.history.map((m) => m.seq)).toEqual([1]);
  });

  it("reads its limits from the settings, with safe defaults", () => {
    expect(memoryLimits({})).toEqual({ maxMessages: 24, tokenBudget: 12000 });
    expect(
      memoryLimits({
        ASSISTANT_HISTORY_MAX_MESSAGES: "40",
        ASSISTANT_HISTORY_TOKEN_BUDGET: "20000",
      }),
    ).toEqual({
      maxMessages: 40,
      tokenBudget: 20000,
    });
    expect(memoryLimits({ ASSISTANT_HISTORY_MAX_MESSAGES: "abc" }).maxMessages).toBe(24);
  });
});
