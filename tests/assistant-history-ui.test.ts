// @vitest-environment jsdom
// The assistant's saved conversations in the chat window (Prince, 22 Dec 2026): read from the server per login,
// nothing kept in the browser, history sidebar with search, rename, archive, delete, clear all and memory settings.
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { createElement } from "react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";

vi.mock("@tanstack/react-router", () => ({
  useNavigate: () => vi.fn(),
  useRouterState: ({ select }: { select: (s: unknown) => unknown }) =>
    select({ location: { pathname: "/" } }),
}));
vi.mock("@/lib/approvals-data", () => ({
  loadApprovalItems: async () => ({ items: [], cycle_start: "x" }),
}));
vi.mock("@/lib/tables", () => ({ clearDataTableCache: vi.fn() }));
vi.mock("@/lib/actions", () => ({ approveClients: vi.fn(), contactClients: vi.fn() }));
vi.mock("@/lib/assistant/registry", () => ({ audit: vi.fn() }));

import { Assistant } from "../src/components/assistant/Assistant";
import { CONVERSATIONS_KEY } from "../src/components/assistant/store-key";

Element.prototype.scrollIntoView = (() =>
  Promise.resolve()) as unknown as typeof Element.prototype.scrollIntoView;

type Conv = { id: string; title: string; status: string; messages: { seq: number; role: string; content: string; meta: Record<string, unknown> }[] }; // prettier-ignore
let server: Conv[];
let team: string;
let calls: { method: string; url: string; body: unknown }[];
const json = (b: unknown, status = 200) => new Response(JSON.stringify(b), { status });
const item = (c: Conv) => ({ id: c.id, title: c.title, status: c.status, message_count: c.messages.length, updated_at: "2026-12-22T01:00:00Z" }); // prettier-ignore

beforeEach(() => {
  localStorage.clear();
  sessionStorage.setItem("rgf-handler-name", "Ana");
  team = "ar";
  calls = [];
  server = [
    {
      id: "11111111-1111-4111-8111-111111111111",
      title: "Acme follow-up",
      status: "active",
      messages: [
        { seq: 1, role: "user", content: "Why did Acme not pay?", meta: {} },
        {
          seq: 2,
          role: "assistant",
          content: "Acme disputes invoice 29092.",
          meta: { tools: [{ id: "get_client", status: "done" }] },
        },
      ],
    },
    {
      id: "22222222-2222-4222-8222-222222222222",
      title: "Old archived",
      status: "archived",
      messages: [],
    },
  ];
  globalThis.fetch = (async (url: string, init?: RequestInit) => {
    const u = new URL(String(url), "https://dash.example");
    const method = init?.method ?? "GET";
    const body = init?.body ? JSON.parse(String(init.body)) : undefined;
    calls.push({ method, url: u.pathname + u.search, body });
    const p = u.pathname;
    if (p === "/api/assistant/home") return json({ stats: {}, detail: { health: { urgent: 0, warning: 0 } }, priorities: [], health_events: [], errors: [] }); // prettier-ignore
    if (p === "/api/auth/me") return json({ team });
    if (p === "/api/assistant/business-memory") return json({ items: [{ id: 1, title: "Reminder week", content: "Monday to Sunday", version: 1, updated_by: "Prince", updated_at: "" }] }); // prettier-ignore
    if (p === "/api/assistant/memory-reset") return json({ reset: 1 });
    if (p === "/api/assistant/conversations") {
      if (method === "DELETE") {
        const n = server.length;
        server = [];
        return json({ deleted: n });
      }
      const q = u.searchParams.get("q");
      if (q) return json({ items: server.filter((c) => c.messages.some((m) => m.content.toLowerCase().includes(q.toLowerCase()))).map((c) => ({ ...item(c), snippet: "…Acme disputes…" })) }); // prettier-ignore
      const status = u.searchParams.get("status") ?? "active";
      return json({ items: server.filter((c) => c.status === status).map(item) });
    }
    const m = p.match(/^\/api\/assistant\/conversations\/([^/]+)(\/messages)?/);
    if (m) {
      const c = server.find((x) => x.id === m[1]);
      if (m[2] && method === "POST") {
        const conv = c ?? { id: m[1]!, title: body.title ?? "New", status: "active", messages: [] };
        if (!c) server.push(conv);
        const seqs = body.messages.map(
          (x: { role: string; content: string; meta: Record<string, unknown> }) => {
            conv.messages.push({ seq: conv.messages.length + 1, ...x });
            return conv.messages.length;
          },
        );
        return json({ seqs });
      }
      if (!c) return json({ error: "Conversation not found" }, 404);
      if (method === "GET")
        return json({ ...item(c), messages: c.messages, summary: null, context: null });
      if (method === "PATCH") {
        Object.assign(c, body);
        return json(item(c));
      }
      if (method === "DELETE") {
        server = server.filter((x) => x !== c);
        return json({ deleted: c.id });
      }
    }
    if (p === "/api/assistant/chat")
      return new Response(`data: ${JSON.stringify({ type: "text", delta: "Answer." })}\n\ndata: ${JSON.stringify({ type: "memory", saved: true, user_seq: 1, assistant_seq: 2 })}\n\ndata: {"type":"done"}\n\n`, { status: 200 }); // prettier-ignore
    return json({}, 404);
  }) as typeof fetch;
});
afterEach(() => cleanup());

function mount() {
  const view = render(
    createElement(QueryClientProvider, { client: new QueryClient() }, createElement(Assistant)),
  );
  fireEvent.click(screen.getByLabelText("Open the AI assistant"));
  return view;
}
const openHistory = () =>
  fireEvent.click(screen.getByRole("button", { name: "Conversation history" }));

describe("saved conversations in the chat window", () => {
  it("opens the login's latest conversation from the server (the same on every device)", async () => {
    const { container } = mount();
    await waitFor(() => expect(container.textContent).toContain("Acme disputes invoice 29092."));
    expect(container.textContent).toContain("Why did Acme not pay?");
  });

  it("asks with the conversation id and the new question, and keeps nothing in the browser", async () => {
    server = [];
    const { container } = mount();
    const box = container.querySelector("textarea") as HTMLTextAreaElement;
    fireEvent.change(box, { target: { value: "How many overdue?" } });
    fireEvent.keyDown(box, { key: "Enter" });
    await waitFor(() => expect(container.textContent).toContain("Answer."));
    const chat = calls.find((c) => c.url === "/api/assistant/chat")!;
    const b = chat.body as { conversation_id: string; message: { content: string } };
    expect(b.conversation_id).toMatch(/^[0-9a-f-]{36}$/);
    expect(b.message).toEqual({ content: "How many overdue?" });
    expect(localStorage.getItem(CONVERSATIONS_KEY)).toBeNull();
  });

  it("history: search, rename, archive and the archived tab", async () => {
    mount();
    openHistory();
    await screen.findByText("Acme follow-up");
    fireEvent.change(screen.getByPlaceholderText("Search conversations"), {
      target: { value: "disputes" },
    });
    await waitFor(() => expect(calls.some((c) => c.url.includes("q=disputes"))).toBe(true));
    fireEvent.change(screen.getByPlaceholderText("Search conversations"), {
      target: { value: "" },
    });
    fireEvent.click(await screen.findByRole("button", { name: "Rename Acme follow-up" }));
    fireEvent.change(screen.getByLabelText("Conversation name"), {
      target: { value: "Acme dispute" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Save" }));
    await screen.findByText("Acme dispute");
    fireEvent.click(screen.getByRole("button", { name: "Archive Acme dispute" }));
    await waitFor(() => expect(screen.queryByText("Acme dispute")).toBeNull());
    fireEvent.click(screen.getByRole("tab", { name: "Archived" }));
    await screen.findByText("Acme dispute");
    expect(screen.getByText("Old archived")).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Restore Old archived" }));
    await waitFor(() =>
      expect(server.find((c) => c.title === "Old archived")!.status).toBe("active"),
    );
  });

  it("deleting asks first; Cancel deletes nothing", async () => {
    mount();
    openHistory();
    fireEvent.click(await screen.findByRole("button", { name: "Delete Acme follow-up" }));
    const dialog = screen.getByRole("alertdialog");
    expect(dialog.textContent).toMatch(
      /Clients, invoices, reminders and audit logs are not touched/,
    );
    fireEvent.click(within(dialog).getByRole("button", { name: "Cancel" }));
    expect(calls.some((c) => c.method === "DELETE")).toBe(false);
    fireEvent.click(screen.getByRole("button", { name: "Delete Acme follow-up" }));
    fireEvent.click(
      within(screen.getByRole("alertdialog")).getByRole("button", { name: "Delete" }),
    );
    await waitFor(() => expect(server.some((c) => c.title === "Acme follow-up")).toBe(false));
  });

  it("Clear all history asks first, then deletes everything of this login", async () => {
    mount();
    openHistory();
    fireEvent.click(await screen.findByRole("button", { name: "Clear all history" }));
    fireEvent.click(
      within(screen.getByRole("alertdialog")).getByRole("button", { name: "Delete everything" }),
    );
    await waitFor(() =>
      expect(
        calls.some(
          (c) => c.method === "DELETE" && c.url === "/api/assistant/conversations?confirm=true",
        ),
      ).toBe(true),
    );
    await screen.findByText("No conversations yet.");
  });

  it("memory settings: reset asks first; the AR login reads business memory but cannot change it", async () => {
    mount();
    openHistory();
    fireEvent.click(await screen.findByRole("button", { name: "Memory settings" }));
    await screen.findByText("Reminder week");
    expect(screen.getByRole("region", { name: "Memory settings" }).textContent).toContain(
      "Only the admin login can change them.",
    );
    expect(screen.queryByRole("button", { name: "Add" })).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "Reset all conversation memory" }));
    fireEvent.click(
      within(screen.getByRole("alertdialog")).getByRole("button", { name: "Reset all" }),
    );
    await waitFor(() =>
      expect(calls.some((c) => c.url === "/api/assistant/memory-reset")).toBe(true),
    );
  });

  it("the admin login can add business memory", async () => {
    team = "admin";
    mount();
    openHistory();
    fireEvent.click(await screen.findByRole("button", { name: "Memory settings" }));
    fireEvent.click(await screen.findByRole("button", { name: "Add" }));
    fireEvent.change(screen.getByLabelText("Title"), { target: { value: "Terms" } });
    fireEvent.change(screen.getByLabelText("Content"), {
      target: { value: "Net 30 means 30 days." },
    });
    fireEvent.click(screen.getByRole("button", { name: "Save" }));
    await waitFor(() =>
      expect(
        calls.find((c) => c.method === "POST" && c.url === "/api/assistant/business-memory")?.body,
      ).toEqual({
        title: "Terms",
        content: "Net 30 means 30 days.",
      }),
    );
  });

  it("conversations saved only in this browser can be moved to the login's history, then leave the browser", async () => {
    localStorage.setItem(
      CONVERSATIONS_KEY,
      JSON.stringify([{ id: "old1", title: "From last week", messages: [{ role: "user", content: "hello" }, { role: "assistant", content: "hi" }] }]),
    ); // prettier-ignore
    mount();
    openHistory();
    fireEvent.click(await screen.findByRole("button", { name: "Move to my history" }));
    await waitFor(() => expect(server.some((c) => c.title === "From last week")).toBe(true));
    expect(localStorage.getItem(CONVERSATIONS_KEY)).toBeNull();
  });

  it("says so when the history is unavailable, and the chat still opens", async () => {
    globalThis.fetch = (async (url: string) =>
      String(url).includes("/api/assistant/conversations")
        ? json({ error: "Conversation history is unavailable right now. Please try again." }, 503)
        : json({ stats: {}, detail: { health: { urgent: 0, warning: 0 } }, priorities: [], health_events: [], errors: [] })) as typeof fetch; // prettier-ignore
    const { container } = mount();
    await waitFor(() =>
      expect(container.textContent).toContain("Conversation history is unavailable right now"),
    );
    expect(container.querySelector("textarea")).toBeTruthy();
  });
});
