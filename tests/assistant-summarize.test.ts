// Rolling conversation summaries: what the summariser is asked and what is kept.
import { describe, expect, it, vi } from "vitest";
import { summarizeConversation } from "../src/lib/assistant/summarize";

describe("summarizeConversation", () => {
  it("folds the previous summary and the older messages into one new summary", async () => {
    const ask = vi.fn(
      async () => "  Acme disputed invoice 29092. Open: is the credit note issued?  ",
    );
    const text = await summarizeConversation({
      previous: "Discussed the overdue list.",
      messages: [
        { seq: 3, role: "user", content: "Why did Acme not pay?" },
        { seq: 4, role: "assistant", content: "Acme says invoice 29092 is wrong." },
      ],
      ask,
    });
    expect(text).toBe("Acme disputed invoice 29092. Open: is the credit note issued?");
    const [system, user] = ask.mock.calls[0]! as unknown as [string, string];
    expect(system).toMatch(/findings and decisions/i);
    expect(system).toMatch(/unresolved questions/i);
    expect(system).toMatch(/amounts.*not current/i);
    expect(user).toContain("Discussed the overdue list.");
    expect(user).toContain("User: Why did Acme not pay?");
    expect(user).toContain("Assistant: Acme says invoice 29092 is wrong.");
  });

  it("an empty answer from the model is a failure, never an empty summary", async () => {
    await expect(
      summarizeConversation({
        previous: "",
        messages: [{ seq: 1, role: "user", content: "x" }],
        ask: async () => " ",
      }),
    ).rejects.toThrow(/empty/);
  });

  it("keeps the summary to a sensible length", async () => {
    const text = await summarizeConversation({
      previous: "",
      messages: [{ seq: 1, role: "user", content: "x" }],
      ask: async () => "y".repeat(20000),
    });
    expect(text.length).toBeLessThanOrEqual(6000);
  });
});
