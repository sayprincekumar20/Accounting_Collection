import { createFileRoute } from "@tanstack/react-router";
import { getEnv } from "@/lib/env";
import { runAction, toolDefinitions, type ActionContext } from "@/lib/assistant/registry";
import { loadCore } from "@/lib/assistant/tools";
import { runChatLoop, type Msg, type ToolCall } from "@/lib/assistant/chat-loop";
import { userFacingError } from "@/lib/assistant/errors";
import { ownerOf } from "@/lib/assistant/owner";
import { MemoryError } from "@/lib/assistant/memory-store";
import { memoryLimits } from "@/lib/assistant/context-window";
import {
  focusFromTool,
  openMemoryTurn,
  rememberTurn,
  type MemoryTurn,
} from "@/lib/assistant/memory-chat";

// AI assistant chat endpoint: OpenAI chat completions with the Action Registry as tools, streamed to the
// dashboard as server-sent events. Events: text, tool, working_set, ui, confirm, done, error.
const MAX_STEPS = 6;
// One model turn may take this long (streaming included); a stuck request ends with a clear message.
const MODEL_TIMEOUT_MS = 120_000;
const UUID_RE = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;

/** One non-streamed model answer (used for conversation summaries). */
async function openaiText(apiKey: string, model: string, system: string, user: string) {
  const res = await fetch("https://api.openai.com/v1/chat/completions", {
    method: "POST",
    headers: { Authorization: `Bearer ${apiKey}`, "Content-Type": "application/json" },
    body: JSON.stringify({
      model,
      messages: [
        { role: "system", content: system },
        { role: "user", content: user },
      ],
      temperature: 0.1,
    }),
    signal: AbortSignal.timeout(60_000),
  });
  if (!res.ok) throw new Error(`OpenAI error ${res.status}`);
  const j = (await res.json()) as { choices?: { message?: { content?: string } }[] };
  return j.choices?.[0]?.message?.content ?? "";
}

function systemPrompt(ctx: ActionContext, workingLabel: string, extra: string): string {
  const now = new Date(Date.now() + 8 * 3600000).toISOString().replace("T", " ").slice(0, 16);
  return [
    "You are the operations assistant of the Rare Global Food AR collections dashboard (accounts receivable,",
    "overdue invoices, reminders by email / SMS / Viber / WhatsApp, calls by the voice agent Grace, approvals, promises).",
    `Now (Manila): ${now}. User: ${ctx.userName || "dashboard user"}. Current page: ${ctx.page || "/"}.${extra}`,
    `Working set (result of the previous search): ${ctx.workingSet.length ? ctx.workingSet.length + " clients (" + workingLabel + ")" : "none"}.`,
    "Rules:",
    "- Always get facts from the tools; never invent clients, amounts, dates or statuses. If a tool returns nothing, say so.",
    "- Earlier answers in this conversation and its summary are history: for current amounts, balances and statuses call the tools again. If it is unclear which client or list the user means, ask instead of guessing.",
    "- Follow-up questions about 'them', 'these', 'those clients' or a narrower filter: call the tool with use_working_set=true.",
    "- 'This client', 'the client', 'he' or 'they' with a working set of ONE client (or the client the user is looking at) means that client: use its name, never ask which client.",
    "- Call the tool that answers the question directly; do not call the same tool twice with the same arguments, and do not load the client again when its data is already above.",
    "- Present lists as concise markdown tables (amounts as PHP 1,234.56); totals first, then the table; max ~25 rows, then say how many more.",
    "- When the user asks to open / show / go to a page or a client, call navigate.",
    "- For questions about system or workflow problems (SMS phone, credit, stuck queues, failing runs) call workflow_health.",
    "- An attached contact list appears in the conversation as [LIST CONTEXT]. Answer questions about that list (names, sheets, statuses, who is blocked or not found) directly from it, as a short table; never search the clients for the file name. To review a sheet, the user picks it (or types its name).",
    "- Actions that send messages, call clients or change data need the user's confirmation; the dashboard asks them. Do not claim an action ran unless the tool result says so.",
    "- Issues come in two kinds that are never mixed: CUSTOMER ESCALATIONS (cases a client raised: disputes, payment claims, callbacks, document requests, wrong contacts) and SYSTEM NOTIFICATIONS (workflow failures, automation and integration errors). Always say which kind you are talking about; list them in separate sections.",
    "- To help with an issue: diagnose_issue first (it records the diagnosis), explain the likely cause in plain words, then recommend the next step. Recovery (run_recovery, prepare_reminder, update_issue) only after the user agrees; the dashboard asks them to confirm. Close an issue (update_issue DONE) only with the final resolution.",
    "- You can contact a client for the user: contact_client_now makes one Grace call or sends one SMS, Viber, WhatsApp or email reminder with the statement PDF, to one client at a time. Never refuse such a request by saying the engine does it by itself. For several clients, take them one by one, or approve them (approve_clients) so the weekly run contacts them.",
    "- Accounts with 5+ branches are locked (PDF statement only). When the user wants to call or text one: first explain the rule in one sentence, then offer the unlock with approve_clients (approve=true, allow_multibranch=true). After the user confirms it, go on with contact_client_now, which has its own confirmation. Say that an unlocked, approved account is also contacted by the weekly run.",
    "- When an action is refused, tell the user the reason in plain words and the next step that would allow it. If no action does what the user asks, say so and name the page where it is done.",
    "- Without a request to contact someone now, the reminder engine texts and calls approved clients by itself (one text and one call per client per week, on the planned day). call_again (run_recovery) repeats a weekly call Grace could not connect.",
    "- Who is due today or this week, and why that day: contact_plan. Daily or weekly results (texts, calls, replies, promises, collected): period_report. Whether sending is locked or the engine has problems: workflow_health.",
    "- Why a client was or was not texted / called: why_not_contacted. The statement a client last received: client_statement (give the preview_url as a markdown link). Replies the reply agent drafted and AR has to review: reply_drafts (with id to open one). An Excel of the daily or weekly report: download_report.",
    "- The reminder week runs Monday to Sunday; approvals are valid for the current week only (a weekend approval counts for the next week). Each approved client is texted and called on its preferred day (Zoho Collection Schedule) if still ahead, otherwise Wednesday to Friday.",
    "- Be brief and businesslike. Answer in the user's language.",
  ].join("\n");
}

async function* openaiStream(
  apiKey: string,
  model: string,
  messages: Msg[],
  tools: unknown[],
  toolChoice: "auto" | "none",
): AsyncGenerator<{ text?: string; calls?: ToolCall[] }> {
  const res = await fetch("https://api.openai.com/v1/chat/completions", {
    method: "POST",
    headers: { Authorization: `Bearer ${apiKey}`, "Content-Type": "application/json" },
    signal: AbortSignal.timeout(MODEL_TIMEOUT_MS),
    body: JSON.stringify({
      model,
      messages,
      tools,
      tool_choice: toolChoice,
      stream: true,
      temperature: 0.2,
    }),
  });
  if (!res.ok || !res.body)
    throw new Error(
      `OpenAI error ${res.status}: ${(await res.text().catch(() => "")).slice(0, 300)}`,
    );
  const reader = res.body.getReader();
  const dec = new TextDecoder();
  let buf = "";
  const calls: { id: string; name: string; args: string }[] = [];
  for (;;) {
    const { value, done } = await reader.read();
    if (done) break;
    buf += dec.decode(value, { stream: true });
    let i;
    while ((i = buf.indexOf("\n")) >= 0) {
      const line = buf.slice(0, i).trim();
      buf = buf.slice(i + 1);
      if (!line.startsWith("data:")) continue;
      const payload = line.slice(5).trim();
      if (payload === "[DONE]") continue;
      let j: {
        choices?: {
          delta?: {
            content?: string;
            tool_calls?: {
              index: number;
              id?: string;
              function?: { name?: string; arguments?: string };
            }[];
          };
        }[];
      };
      try {
        j = JSON.parse(payload);
      } catch {
        continue;
      }
      const d = j.choices?.[0]?.delta;
      if (!d) continue;
      if (d.content) yield { text: d.content };
      for (const tc of d.tool_calls ?? []) {
        const c = (calls[tc.index] ||= { id: "", name: "", args: "" });
        if (tc.id) c.id = tc.id;
        if (tc.function?.name) c.name += tc.function.name;
        if (tc.function?.arguments) c.args += tc.function.arguments;
      }
    }
  }
  if (calls.length)
    yield {
      calls: calls.filter(Boolean).map((c) => ({
        id: c.id,
        type: "function",
        function: { name: c.name, arguments: c.args || "{}" },
      })),
    };
}

export const Route = createFileRoute("/api/assistant/chat")({
  server: {
    handlers: {
      POST: async ({ request }) => {
        // JSON only: a plain form post from another page cannot start an action.
        if (!(request.headers.get("content-type") || "").toLowerCase().includes("application/json"))
          return new Response(JSON.stringify({ error: "send JSON" }), { status: 415 });
        let body: {
          messages?: { role: string; content: string }[];
          context?: {
            page?: string;
            client?: string;
            workingSet?: { ids?: string[]; label?: string };
          };
          user_name?: string;
          session_id?: string;
          confirm?: { id: string; args: unknown };
          /** Saved conversation (memory): its history is read from the backend, not from `messages`. */
          conversation_id?: string;
          /** The new question (with a contact list's context), when conversation_id is set. */
          message?: { content?: string; context?: string };
        };
        try {
          body = await request.json();
        } catch {
          return new Response(JSON.stringify({ error: "invalid JSON" }), { status: 400 });
        }
        const apiKey = await getEnv("OPENAI_API_KEY");
        if (!apiKey)
          return new Response(JSON.stringify({ error: "OPENAI_API_KEY is not configured" }), {
            status: 503,
          });
        const model = (await getEnv("OPENAI_MODEL")) || "gpt-4.1";
        const ws = body.context?.workingSet ?? {};
        // The typed name is only a label: the signed-in team comes from the session, so the audit log and the
        // approvals made in the chat show which login did it. The same owner holds the conversation history.
        const typed = String(body.user_name || "dashboard user").slice(0, 60);
        const owner = await ownerOf(request, typed);
        const ctx: ActionContext = {
          userName: owner ? owner.actor : typed,
          sessionId: String(body.session_id || "").slice(0, 80),
          page: String(body.context?.page || "/").slice(0, 200),
          workingSet: (ws.ids ?? []).map(String).slice(0, 2000),
        };
        const extra = body.context?.client
          ? ` The user is looking at client: ${String(body.context.client).slice(0, 200)}.`
          : "";
        const cid =
          body.conversation_id && UUID_RE.test(body.conversation_id) ? body.conversation_id : "";
        const newMessage =
          typeof body.message?.content === "string" && body.message.content.trim()
            ? {
                content: body.message.content.slice(0, 6000),
                ...(body.message.context ? { context: String(body.message.context) } : {}),
              }
            : null;
        // Without memory (or when it is down): the history the browser sent, as before.
        const sentHistory: Msg[] = (body.messages ?? [])
          .filter(
            (m) =>
              m && (m.role === "user" || m.role === "assistant") && typeof m.content === "string",
          )
          .slice(-16)
          .map((m) => ({
            role: m.role as "user" | "assistant",
            content: m.content.slice(0, 6000),
          }));
        if (!sentHistory.length && newMessage)
          sentHistory.push({
            role: "user",
            content: newMessage.context
              ? `${newMessage.content}\n\n[LIST CONTEXT, not shown to the user]\n${newMessage.context}`
              : newMessage.content,
          });
        if (!sentHistory.length && !body.confirm && !(cid && newMessage))
          return new Response(JSON.stringify({ error: "no message" }), { status: 400 });

        const stream = new TransformStream<Uint8Array, Uint8Array>();
        const writer = stream.writable.getWriter();
        const enc = new TextEncoder();
        const send = (ev: Record<string, unknown>) =>
          writer.write(enc.encode(`data: ${JSON.stringify(ev)}\n\n`));

        (async () => {
          // What the answer is made of, saved with it: text, tool statuses, a confirmation, a composer.
          let answer = "";
          const tools: { id: string; status: string; summary?: string }[] = [];
          const meta: Record<string, unknown> = {};
          let focusClient = "";
          let mem: MemoryTurn | null = null;
          const sendAndKeep = async (ev: Record<string, unknown>) => {
            if (ev["type"] === "text") answer += String(ev["delta"] ?? "");
            if (ev["type"] === "tool") {
              const t = {
                id: String(ev["id"]),
                status: String(ev["status"]),
              } as (typeof tools)[number];
              if (ev["summary"] != null) t.summary = String(ev["summary"]).slice(0, 300);
              const k = tools.findIndex((x) => x.id === t.id && x.status === "running");
              if (k >= 0) tools[k] = t;
              else tools.push(t);
            }
            if (ev["type"] === "confirm")
              meta["confirm"] = {
                id: ev["id"],
                args: ev["args"],
                description: ev["description"],
                ...(ev["preview"] ? { preview: ev["preview"] } : {}),
                state: "pending",
              };
            if (ev["type"] === "ui" && ev["op"] === "reminder")
              meta["reminder"] = { clientId: ev["client_id"], channel: ev["channel"] };
            await send(ev);
          };
          try {
            let workingLabel = String(ws.label || "");
            let history = sentHistory;
            let memoryExtra = "";
            if (cid && owner) {
              try {
                mem = await openMemoryTurn({
                  owner,
                  conversationId: cid,
                  userMessage: newMessage,
                  limits: memoryLimits(process.env),
                  ask: (system, user) => openaiText(apiKey, model, system, user),
                });
                history = mem.history;
                memoryExtra = mem.systemExtra;
                focusClient = mem.focusClient;
                if (mem.workingSet && !ctx.workingSet.length) {
                  ctx.workingSet = mem.workingSet.ids.slice(0, 2000);
                  workingLabel = mem.workingSet.label;
                }
                for (const w of mem.warnings)
                  await send({ type: "memory", saved: true, warning: w });
              } catch (e) {
                // Another login's conversation (or a bad id): refuse, never fall back to a history from the browser.
                if (e instanceof MemoryError && e.status >= 400 && e.status < 500) {
                  await send({
                    type: "error",
                    message: "This conversation is not available for this login. Start a new chat.",
                  });
                  return;
                }
                console.error("[assistant-memory] unavailable:", e);
                mem = null;
                await send({
                  type: "memory",
                  saved: false,
                  message:
                    "History could not be saved right now; this answer uses this window only.",
                });
              }
            }
            const messages: Msg[] = [
              { role: "system", content: systemPrompt(ctx, workingLabel, extra + memoryExtra) },
              ...history,
            ];
            // A confirmed write action from the previous turn: run it now and let the model report the result.
            if (body.confirm) {
              await sendAndKeep({ type: "tool", id: body.confirm.id, status: "running" });
              const r = await runAction(body.confirm.id, body.confirm.args, ctx, true);
              await sendAndKeep({
                type: "tool",
                id: body.confirm.id,
                status: r.ok ? "done" : "error",
                summary: r.ok ? r.result?.summary : r.error,
              });
              if (r.ok && r.result?.workingSet) {
                ctx.workingSet = r.result.workingSet.ids;
                workingLabel = r.result.workingSet.label;
                await send({ type: "working_set", ...r.result.workingSet });
              }
              if (r.ok && r.result?.ui) await sendAndKeep({ type: "ui", ...r.result.ui });
              messages.push({
                role: "user",
                content: `[The user confirmed the action ${body.confirm.id}. Result: ${JSON.stringify(r.ok ? r.result?.data : { error: r.error }).slice(0, 8000)}] Report the outcome briefly and exactly: a refused or failed action did not happen. If it was a step towards something the user asked for earlier in this conversation (an unlock before a call), go on with that next step now.`,
              });
            }
            // Warm the client, approval and queue data while the model reads the question: most tools need it.
            void loadCore().catch(() => undefined);
            const defs = await toolDefinitions();
            await runChatLoop({
              messages,
              tools: defs,
              maxSteps: MAX_STEPS,
              complete: (m, t, choice) => openaiStream(apiKey, model, m, t, choice),
              runTool: (id, args) => runAction(id, args, ctx),
              send: sendAndKeep,
              onWorkingSet: (w) => {
                ctx.workingSet = w.ids;
                workingLabel = w.label;
              },
              onToolResult: (name, args, r) => {
                const f = r.ok ? focusFromTool(name, args, r.result?.data) : "";
                if (f) focusClient = f;
              },
            });
            if (mem && owner && cid) {
              if (tools.length) meta["tools"] = tools;
              try {
                const assistantSeq = await rememberTurn({
                  owner,
                  conversationId: cid,
                  answer,
                  meta,
                  focusClient,
                  workingSet: ctx.workingSet.length
                    ? { ids: ctx.workingSet, label: workingLabel }
                    : null,
                  lastTools: tools.map((x) => ({
                    id: x.id,
                    ...(x.summary ? { summary: x.summary } : {}),
                  })),
                });
                await send({
                  type: "memory",
                  saved: true,
                  user_seq: mem.userSeq,
                  assistant_seq: assistantSeq,
                });
              } catch (e) {
                console.error("[assistant-memory] save failed:", e);
                await send({
                  type: "memory",
                  saved: false,
                  message: "This answer could not be saved.",
                });
              }
            }
            await send({ type: "done" });
          } catch (e) {
            console.error("[assistant] chat failed:", e);
            await send({ type: "error", message: userFacingError(e) });
          } finally {
            await writer.close();
          }
        })();

        return new Response(stream.readable, {
          headers: {
            "Content-Type": "text/event-stream",
            "Cache-Control": "no-store",
            Connection: "keep-alive",
          },
        });
      },
    },
  },
});
