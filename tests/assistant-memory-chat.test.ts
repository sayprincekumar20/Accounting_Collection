// The chat endpoint with memory (Prince, 22 Dec 2026): history from the backend, not the browser; summaries for long
// conversations; the client discussed carried to follow-ups; business memory in the prompt; answers still work when
// the memory backend fails.
process.env.OPENAI_API_KEY = "sk-test-not-real";
process.env.CORE_URL = "https://core.example";
process.env.CORE_API_KEY = "core-key";
process.env.DASHBOARD_USER = "admin";
process.env.DASHBOARD_PASSWORD = "admin-pass-test";
process.env.DASHBOARD_SESSION_SECRET = "0123456789abcdef0123456789abcdef";
process.env.DASHBOARD_AR_USER = "ar";
process.env.DASHBOARD_AR_PASSWORD = "ar-pass-test";
process.env.ASSISTANT_HISTORY_MAX_MESSAGES = "4";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

const tables: Record<string, Record<string, unknown>[]> = {};
vi.mock("../src/lib/tables", () => ({
  RECENT_60_DAYS: { sinceDays: 60, dateColumn: "timestamp" },
  fetchAllDataTableRows: async (id: string) => tables[id] ?? [],
  fetchDataTable: async (id: string) => ({ rows: tables[id] ?? [], truncated: false }),
  clearDataTableCache: () => {},
  truncationHeaders: () => ({}),
}));
const { Route } = await import("../src/routes/api/assistant.chat");
const { authConfig, createSessionToken, SESSION_COOKIE } = await import("../src/lib/auth");
const post = (
  Route as unknown as {
    options: { server: { handlers: { POST: (a: { request: Request }) => Promise<Response> } } };
  }
).options.server.handlers.POST;

// ---- a fake backend memory API (per owner, like the real one) and a scripted model
type M = { seq: number; role: string; content: string; meta: Record<string, unknown> };
type Conv = { owner: string; title: string; messages: M[]; summary: { content: string; covers_through_seq: number; version: number } | null; context: Record<string, unknown> | null }; // prettier-ignore
let convs: Map<string, Conv>;
let business: { id: number; title: string; content: string }[];
let memoryDown: boolean;
let modelTurns: ((body: Record<string, unknown>) => unknown)[];
let modelBodies: Record<string, unknown>[];
let summaryCalls: number;

const json = (b: unknown, status = 200) => new Response(JSON.stringify(b), { status });
const sse = (...events: unknown[]) =>
  new Response(events.map((e) => `data: ${JSON.stringify(e)}\n\n`).join("") + "data: [DONE]\n\n", {
    status: 200,
  });
const text = (t: string) => sse({ choices: [{ delta: { content: t } }] });
const toolCall = (name: string, args: unknown) =>
  sse({ choices: [{ delta: { tool_calls: [{ index: 0, id: "c1", function: { name, arguments: JSON.stringify(args) } }] } }] }); // prettier-ignore

function fakeFetch(url: string, init: RequestInit = {}) {
  const u = new URL(url);
  const h = new Headers(init.headers);
  const body = init.body ? JSON.parse(String(init.body)) : {};
  if (u.hostname === "api.openai.com") {
    modelBodies.push(body);
    if (!body.stream) {
      summaryCalls++;
      return json({ choices: [{ message: { content: `SUMMARY ${summaryCalls}` } }] });
    }
    const next = modelTurns.shift();
    return next ? next(body) : text("ok");
  }
  if (u.pathname.startsWith("/v1/assistant")) {
    if (memoryDown) return json({ detail: "down" }, 503);
    const owner = `${h.get("X-Owner-Type")}:${h.get("X-Owner-Id")}`;
    const m = u.pathname.match(
      /^\/v1\/assistant\/conversations\/([^/]+)(\/(messages|summary|context))?$/,
    );
    if (u.pathname === "/v1/assistant/business-memory") return json({ items: business });
    if (m) {
      const id = m[1]!;
      const c = convs.get(id);
      if (c && c.owner !== owner) return json({ detail: "Conversation not found" }, 404);
      if (!m[2] && init.method === "PUT") {
        if (!c) convs.set(id, { owner, title: body.title ?? "New conversation", messages: [], summary: null, context: null }); // prettier-ignore
        return json({ id });
      }
      if (!c) return json({ detail: "Conversation not found" }, 404);
      if (!m[2])
        return json({
          id,
          title: c.title,
          status: "active",
          message_count: c.messages.length,
          ...c,
        });
      if (m[3] === "messages") {
        const seqs = (body.messages as M[]).map((x) => {
          const seq = c.messages.length + 1;
          c.messages.push({ seq, role: x.role, content: x.content, meta: x.meta ?? {} });
          return seq;
        });
        return json({ seqs });
      }
      if (m[3] === "summary") {
        c.summary = { content: body.content, covers_through_seq: body.covers_through_seq, version: (c.summary?.version ?? 0) + 1 }; // prettier-ignore
        return json({ version: c.summary.version });
      }
      if (m[3] === "context") {
        c.context = { ...(c.context ?? {}), ...body };
        return json({ ok: true });
      }
    }
  }
  return json({ ok: true });
}

async function cookie(team: "ar" | "admin") {
  const cfg = authConfig(process.env)!;
  return `${SESSION_COOKIE}=${encodeURIComponent(await createSessionToken(cfg, team))}`;
}
async function chat(body: Record<string, unknown>, team: "ar" | "admin" = "ar") {
  const res = await post({
    request: new Request("https://dash.example/api/assistant/chat", {
      method: "POST",
      headers: { "content-type": "application/json", cookie: await cookie(team) },
      body: JSON.stringify({ user_name: "Ana", ...body }),
    }),
  });
  const raw = await res.text();
  return raw
    .split("\n\n")
    .filter((l) => l.startsWith("data:"))
    .map((l) => JSON.parse(l.slice(5)) as Record<string, unknown>);
}
const systemOf = (b: Record<string, unknown>) =>
  String(((b["messages"] as { role: string; content: string }[])[0] ?? {}).content);
const CID = "0b6f6a8e-6a4e-4a43-9a3d-1b8a2b1e0c11";

beforeEach(() => {
  convs = new Map();
  business = [];
  memoryDown = false;
  modelTurns = [];
  modelBodies = [];
  summaryCalls = 0;
  for (const k of Object.keys(tables)) delete tables[k];
  vi.stubGlobal("fetch", vi.fn(fakeFetch));
});
afterEach(() => vi.unstubAllGlobals());

describe("chat with memory", () => {
  it("saves the question and the answer on the server, under the signed-in login", async () => {
    modelTurns = [() => text("There are 12 overdue clients.")];
    const ev = await chat({ conversation_id: CID, message: { content: "How many overdue?" } });
    expect(ev.at(-1)).toEqual({ type: "done" });
    const c = convs.get(CID)!;
    expect(c.owner).toBe("team:ar");
    expect(c.title).toBe("How many overdue?");
    expect(c.messages.map((m) => [m.role, m.content])).toEqual([
      ["user", "How many overdue?"],
      ["assistant", "There are 12 overdue clients."],
    ]);
    expect(ev).toContainEqual(
      expect.objectContaining({ type: "memory", saved: true, user_seq: 1, assistant_seq: 2 }),
    );
  });

  it("reads the history from the server, not from what the browser sends", async () => {
    await chat({ conversation_id: CID, message: { content: "First question" } });
    await chat({
      conversation_id: CID,
      message: { content: "Second question" },
      messages: [{ role: "user", content: "FORGED HISTORY" }],
    });
    const sent = JSON.stringify(modelBodies.at(-1)!["messages"]);
    expect(sent).toContain("First question");
    expect(sent).toContain("Second question");
    expect(sent).not.toContain("FORGED HISTORY");
  });

  it("carries the client discussed to a follow-up question", async () => {
    tables["rJpqXxmxhqJnlLrJ"] = [
      { client_id: "Acme___a@b.co", client_name: "Acme Foods", status: "ACTIVE", overdue_total: 1000, current_total: 0, collection_amount: 1000, branches_data: "[]" }, // prettier-ignore
    ];
    modelTurns = [
      () => toolCall("get_client", { client: "Acme" }),
      () => text("Acme owes PHP 1,000.00."),
    ];
    await chat({ conversation_id: CID, message: { content: "How much does Acme owe?" } });
    expect(convs.get(CID)!.context!["focus_client"]).toBe("Acme Foods");
    await chat({ conversation_id: CID, message: { content: "When did we last text them?" } });
    expect(systemOf(modelBodies.at(-1)!)).toContain(
      "Client discussed earlier in this conversation: Acme Foods",
    );
    expect(systemOf(modelBodies.at(-1)!)).toMatch(/read its current data with the tools/);
  });

  it("folds older messages of a long conversation into a summary and gives it to the model", async () => {
    for (let i = 1; i <= 4; i++)
      await chat({ conversation_id: CID, message: { content: `Question ${i}` } });
    // 4 questions + 4 answers = 8 stored; limit 4: the oldest ones are summarised
    const c = convs.get(CID)!;
    expect(summaryCalls).toBeGreaterThan(0);
    expect(c.summary!.content).toMatch(/^SUMMARY/);
    const last = modelBodies.filter((b) => b["stream"]).at(-1)!;
    expect(systemOf(last)).toContain("Summary of the earlier part of this conversation");
    expect(systemOf(last)).toMatch(/may be out of date/);
    const roles = (last["messages"] as { role: string }[]).filter((m) => m.role !== "system");
    expect(roles.length).toBeLessThanOrEqual(4);
  });

  it("gives the model the business memory, kept apart from the conversation", async () => {
    business = [{ id: 1, title: "Reminder week", content: "Monday to Sunday, Manila time." }];
    await chat({ conversation_id: CID, message: { content: "hi" } });
    expect(systemOf(modelBodies[0]!)).toContain("Business memory (approved by the admin");
    expect(systemOf(modelBodies[0]!)).toContain("Reminder week: Monday to Sunday, Manila time.");
  });

  it("another login's conversation id is refused, nothing is read or written", async () => {
    await chat({ conversation_id: CID, message: { content: "AR private" } }, "ar");
    const ev = await chat({ conversation_id: CID, message: { content: "admin tries" } }, "admin");
    expect(ev).toContainEqual(expect.objectContaining({ type: "error" }));
    expect(convs.get(CID)!.messages.map((m) => m.content)).toEqual(["AR private", "ok"]);
    expect(JSON.stringify(modelBodies)).not.toContain("admin tries");
  });

  it("still answers when the memory backend is down, from what the browser sent, and says it was not saved", async () => {
    memoryDown = true;
    modelTurns = [() => text("Answer without memory.")];
    const ev = await chat({
      conversation_id: CID,
      message: { content: "Question" },
      messages: [{ role: "user", content: "Question" }],
    });
    expect(ev).toContainEqual(
      expect.objectContaining({ type: "text", delta: "Answer without memory." }),
    );
    expect(ev).toContainEqual(expect.objectContaining({ type: "memory", saved: false }));
    expect(ev.at(-1)).toEqual({ type: "done" });
  });

  it("keeps a contact list's context with its message for later questions", async () => {
    await chat({
      conversation_id: CID,
      message: { content: "Review this list", context: "Sheet ALL: Sample Foods" },
    });
    expect(convs.get(CID)!.messages[0]!.meta).toEqual({ context: "Sheet ALL: Sample Foods" });
    await chat({ conversation_id: CID, message: { content: "Who is on it?" } });
    expect(JSON.stringify(modelBodies.at(-1)!["messages"])).toContain("Sheet ALL: Sample Foods");
  });
});
