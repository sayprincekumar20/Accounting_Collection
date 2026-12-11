// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { createElement, type ReactNode } from "react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, fireEvent, render, screen, within } from "@testing-library/react";

vi.mock("@tanstack/react-router", () => ({
  createFileRoute: () => (opts: Record<string, unknown>) => ({ ...opts }),
  Link: ({ children }: { children: ReactNode }) => createElement("a", null, children),
}));
vi.mock("@/components/AppShell", () => ({
  AppShell: ({ children, actions }: { children: ReactNode; actions?: ReactNode }) =>
    createElement("div", null, actions, children),
}));
vi.mock("@/components/conversation/ConversationView", () => ({
  ConversationView: (p: { clientId: string }) =>
    createElement("div", { "data-testid": "panel" }, `conversation of ${p.clientId}`),
}));
const { Route } = await import("../src/routes/conversations");
const Page = (Route as unknown as { component: () => ReactNode }).component;

const last = (author: string, text: string, channel = "viber") => ({
  at: "2026-12-11T01:00:00+00:00",
  kind: author,
  channel,
  author,
  text,
  status: "sent",
  ref: "x",
  detail: {},
});
const row = (id: string, over: Record<string, unknown>) => ({
  company_key: id.toLowerCase(),
  client_id: `${id}___1`,
  client_name: id,
  last: last("client", `${id} wrote`),
  active_promise: null,
  holds: 0,
  open_escalations: 0,
  drafts_waiting: 0,
  waiting_since: null,
  last_failed_send: null,
  ...over,
});
const items = [
  row("Bravo", { last: last("ai", "AI answered") }),
  row("Alpha", { waiting_since: "2026-12-10T01:00:00+00:00", open_escalations: 1 }),
  row("Charlie", { drafts_waiting: 2, last: last("ai_draft", "a draft", "email") }),
];
let urls: string[] = [];

beforeEach(() => {
  urls = [];
  vi.stubGlobal(
    "fetch",
    vi.fn(async (url: string) => {
      urls.push(String(url));
      const state = new URL(String(url), "https://d.example").searchParams.get("state");
      const shown = state === "drafts" ? items.filter((i) => i.drafts_waiting) : items;
      return Response.json({
        items: shown,
        counts: { waiting: 1, escalated: 1, drafts: 1, promised: 0, failed: 0 },
      });
    }),
  );
});
afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});
const show = () =>
  render(
    createElement(
      QueryClientProvider,
      { client: new QueryClient({ defaultOptions: { queries: { retry: false } } }) },
      createElement(Page),
    ),
  );

describe("Messages: all clients", () => {
  it("one row per client, those waiting for us first", async () => {
    show();
    await screen.findByText("Alpha");
    const names = screen
      .getAllByTestId("conv-row")
      .map((r) => within(r).getByTestId("name").textContent);
    expect(names).toEqual(["Alpha", "Bravo", "Charlie"]);
  });
  it("a card filters to its clients", async () => {
    show();
    await screen.findByText("Alpha");
    fireEvent.click(screen.getByRole("button", { name: /AI drafts/ }));
    await screen.findByText("a draft");
    expect(urls.at(-1)).toContain("state=drafts");
    expect(screen.queryByText("Alpha")).toBeNull();
  });
  it("clicking a row opens the client's conversation beside the list", async () => {
    show();
    fireEvent.click(await screen.findByText("Bravo"));
    expect(screen.getByTestId("panel").textContent).toBe("conversation of Bravo___1");
  });
});
