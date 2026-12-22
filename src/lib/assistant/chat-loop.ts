// The AI assistant's conversation loop: ask the model, run the tools it calls, feed the results back, repeat, and
// stream events to the dashboard (text, tool, working_set, ui, confirm). Kept apart from the HTTP route so it can be
// tested with a fake model.
import type { ActionResult } from "./registry";

export type Msg = {
  role: "system" | "user" | "assistant" | "tool";
  content: string | null;
  tool_calls?: ToolCall[];
  tool_call_id?: string;
};
export type ToolCall = {
  id: string;
  type: "function";
  function: { name: string; arguments: string };
};
/** One model turn, streamed: text pieces, then the tool calls (if any). */
export type Completion = (
  messages: Msg[],
  tools: unknown[],
  toolChoice: "auto" | "none",
) => AsyncGenerator<{ text?: string; calls?: ToolCall[] }>;

type ToolRun = {
  ok: boolean;
  result?: ActionResult;
  error?: string;
  needsConfirmation?: { id: string; args: unknown; description: string };
};

const MAX_RESULT = 24000;
/** A tool result as the model reads it: cut when too long, and then it says so (never a silently partial list). */
export function forModel(json: string): string {
  if (json.length <= MAX_RESULT) return json;
  return (
    json.slice(0, MAX_RESULT - 300) +
    ` … [RESULT CUT: only the first ${MAX_RESULT - 300} of ${json.length} characters are shown. Say the list is incomplete and give the totals from the start of the result, or ask the user to narrow the question.]`
  );
}

export async function runChatLoop(opts: {
  messages: Msg[];
  tools: unknown[];
  complete: Completion;
  maxSteps: number;
  runTool: (id: string, args: unknown) => Promise<ToolRun>;
  send: (ev: Record<string, unknown>) => Promise<void>;
  /** A tool changed the working set (follow-up questions use it). */
  onWorkingSet?: (ws: { ids: string[]; label: string }) => void;
  /** Every tool run (once per question): what was asked and what came back. */
  onToolResult?: (name: string, args: unknown, run: ToolRun) => void;
}): Promise<void> {
  const { messages, send } = opts;
  // The same tool with the same arguments is run once per question: the model sometimes asks again.
  const done = new Map<string, Promise<ToolRun>>();
  // One confirmation card per answer: a second one would hide the first.
  let asked = false;

  const runOne = async (call: ToolCall): Promise<string> => {
    let args: unknown = {};
    try {
      args = JSON.parse(call.function.arguments || "{}");
    } catch {
      args = {};
    }
    const name = call.function.name;
    const key = `${name}:${JSON.stringify(args)}`;
    const repeat = done.has(key);
    if (!repeat) {
      await send({ type: "tool", id: name, status: "running" });
      const started = Date.now();
      done.set(
        key,
        opts.runTool(name, args).then((r) => {
          console.info(`[assistant] ${name} ${Date.now() - started} ms${r.ok ? "" : " (error)"}`);
          return r;
        }),
      );
    }
    const r = await done.get(key)!;
    if (!repeat) opts.onToolResult?.(name, args, r);
    if (r.needsConfirmation) {
      if (!repeat && asked) {
        await send({
          type: "tool",
          id: name,
          status: "done",
          summary: "waits for the first confirmation",
        });
        return JSON.stringify({
          status: "not_asked_yet",
          note: "Confirmations go one at a time and another one is already on screen. Tell the user this one comes next; call it again after they decide.",
        });
      }
      asked = true;
      if (!repeat) await send({ type: "confirm", ...r.needsConfirmation });
      return JSON.stringify({
        status: "awaiting_user_confirmation",
        note: "The dashboard is asking the user to confirm. Tell the user what will happen and that they must confirm.",
      });
    }
    if (repeat)
      return JSON.stringify({
        note: "Same call as before in this question; its result is above. Do not call it again.",
      });
    await send({
      type: "tool",
      id: name,
      status: r.ok ? "done" : "error",
      summary: r.ok ? r.result?.summary : r.error,
    });
    if (r.ok && r.result?.workingSet) {
      opts.onWorkingSet?.(r.result.workingSet);
      await send({ type: "working_set", ...r.result.workingSet });
    }
    if (r.ok && r.result?.ui) await send({ type: "ui", ...r.result.ui });
    return forModel(JSON.stringify(r.ok ? r.result?.data : { error: r.error }) ?? "null");
  };

  const turn = async (toolChoice: "auto" | "none") => {
    let calls: ToolCall[] = [];
    let text = "";
    for await (const chunk of opts.complete(messages, opts.tools, toolChoice)) {
      if (chunk.text) {
        text += chunk.text;
        await send({ type: "text", delta: chunk.text });
      }
      if (chunk.calls) calls = chunk.calls;
    }
    return { text, calls };
  };

  for (let step = 0; step < opts.maxSteps; step++) {
    const { text, calls } = await turn("auto");
    if (!calls.length) return;
    messages.push({ role: "assistant", content: text || null, tool_calls: calls });
    // The tools of one turn run at the same time; their answers go back in the order the model asked.
    const results = await Promise.all(calls.map(runOne));
    calls.forEach((c, i) =>
      messages.push({ role: "tool", tool_call_id: c.id, content: results[i]! }),
    );
  }
  // Out of steps: the user still gets an answer from what was found, never a silent stop.
  messages.push({
    role: "user",
    content:
      "[No more tool calls for this question. Answer now from the results above, and say briefly what you could not check.]",
  });
  await turn("none");
}
