// The assistant's conversation loop: model turns, tool calls, and the events the dashboard receives.
import { describe, expect, it, vi } from "vitest";
import { runChatLoop, type Completion, type Msg } from "../src/lib/assistant/chat-loop";

type Call = { id: string; type: "function"; function: { name: string; arguments: string } };
const call = (id: string, name: string, args: Record<string, unknown> = {}): Call => ({
  id, type: "function", function: { name, arguments: JSON.stringify(args) },
}); // prettier-ignore

/** A fake model: one scripted turn per request; records the tool_choice it was asked with. */
function model(turns: ({ text?: string; calls?: Call[] } | ((msgs: unknown[]) => { text?: string; calls?: Call[] }))[]) {
  const choices: string[] = [];
  const complete: Completion = async function* (messages, _tools, toolChoice) {
    choices.push(toolChoice);
    const t = turns.shift();
    const turn = typeof t === "function" ? t(messages) : (t ?? { text: "" });
    if (turn.text) yield { text: turn.text };
    if (turn.calls) yield { calls: turn.calls };
  };
  return { complete, choices };
} // prettier-ignore

const base = (complete: Completion, run: (id: string, args: unknown) => Promise<unknown>) => {
  const events: Record<string, unknown>[] = [];
  return {
    events,
    go: () =>
      runChatLoop({
        messages: [{ role: "user", content: "hi" }],
        tools: [],
        complete,
        maxSteps: 3,
        runTool: async (id, args) => ({ ok: true, result: { data: await run(id, args), summary: id } }),
        send: async (e) => void events.push(e),
      }),
  };
}; // prettier-ignore

describe("assistant chat loop", () => {
  it("one confirmation card per answer: the second waits, so no card hides another", async () => {
    const m = model([
      { calls: [call("c1", "contact", { client: "A" }), call("c2", "contact", { client: "B" })] },
      { text: "Confirm A first." },
    ]);
    const events: Record<string, unknown>[] = [];
    const messages: Msg[] = [{ role: "user", content: "call A and B" }];
    await runChatLoop({
      messages,
      tools: [],
      complete: m.complete,
      maxSteps: 3,
      runTool: async (id, args) => ({
        ok: false,
        needsConfirmation: { id, args, description: "d" },
      }),
      send: async (e) => void events.push(e),
    });
    expect(events.filter((e) => e["type"] === "confirm")).toHaveLength(1);
    expect(String(messages.filter((x) => x.role === "tool")[1]!.content)).toMatch(/one at a time/i);
  });

  it("a result too long for the model is cut with a note saying so, never silently", async () => {
    let seen = "";
    const m = model([
      { calls: [call("c1", "find_clients")] },
      (msgs) => {
        seen = String(
          (msgs as { role: string; content: string }[]).find((x) => x.role === "tool")?.content,
        );
        return { text: "ok" };
      },
    ]);
    const big = {
      clients: Array.from({ length: 2000 }, (_, i) => ({ client: `Client ${i}`, total: i })),
    };
    await base(m.complete, async () => big).go();
    expect(seen.length).toBeLessThan(25000);
    expect(seen).toContain("RESULT CUT");
  });

  it("a tool asked twice with the same arguments runs once; the model gets the same result", async () => {
    const run = vi.fn(async () => ({ client: "A" }));
    const m = model([
      { calls: [call("1", "get_client", { client: "A" })] },
      { calls: [call("2", "get_client", { client: "A" })] },
      { text: "Done." },
    ]);
    const t = base(m.complete, run);
    await t.go();
    expect(run).toHaveBeenCalledTimes(1);
    expect(t.events.filter((e) => e["type"] === "text").map((e) => e["delta"])).toEqual(["Done."]);
  });

  it("several tool calls in one turn run at the same time", async () => {
    let running = 0;
    let most = 0;
    const run = async () => {
      running++;
      most = Math.max(most, running);
      await new Promise((r) => setTimeout(r, 20));
      running--;
      return {};
    };
    const m = model([{ calls: [call("1", "a"), call("2", "b"), call("3", "c")] }, { text: "ok" }]);
    await base(m.complete, run).go();
    expect(most).toBe(3);
  });

  it("when the steps run out it still answers: one last turn without tools", async () => {
    const m = model([
      { calls: [call("1", "a")] },
      { calls: [call("2", "b")] },
      { calls: [call("3", "c")] },
      { text: "Here is what I found." },
    ]);
    const t = base(m.complete, async () => ({}));
    await t.go();
    expect(m.choices).toEqual(["auto", "auto", "auto", "none"]);
    expect(
      t.events.some((e) => e["type"] === "text" && e["delta"] === "Here is what I found."),
    ).toBe(true);
  });

  it("logs how long each tool took", async () => {
    const log = vi.spyOn(console, "info").mockImplementation(() => {});
    const m = model([{ calls: [call("1", "get_client", { client: "A" })] }, { text: "ok" }]);
    await base(m.complete, async () => ({})).go();
    expect(log.mock.calls.some((c) => /\[assistant\] get_client \d+ ms/.test(String(c[0])))).toBe(
      true,
    );
    log.mockRestore();
  });
});
