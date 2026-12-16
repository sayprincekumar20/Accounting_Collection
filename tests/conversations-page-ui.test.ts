// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { createElement, type ReactNode } from "react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";

vi.mock("@tanstack/react-router", () => ({
  createFileRoute: () => (opts: Record<string, unknown>) => ({ ...opts }),
  Link: ({ children }: { children: ReactNode }) => createElement("a", null, children),
}));
vi.mock("@/components/AppShell", () => ({
  AppShell: ({ children, actions }: { children: ReactNode; actions?: ReactNode; fill?: boolean }) =>
    createElement("div", null, actions, children),
}));
vi.mock("@/components/conversation/ConversationView", () => ({
  ConversationView: (p: { clientId: string; onlyChannel?: string }) =>
    createElement(
      "div",
      { "data-testid": "panel", "data-channel": p.onlyChannel ?? "" },
      `conversation of ${p.clientId}`,
    ),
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
  row("ALPHA TRADING INC.", { waiting_since: "2026-12-10T01:00:00+00:00", open_escalations: 1 }),
  row("Charlie", { drafts_waiting: 2, last: last("ai_draft", "a draft", "email") }),
  row("Delta", { match: "…invoice 29092, we paid", last: last("client", "older words") }),
  row("Echo", {
    last: last("followup", "Grace tried calling this customer twice", "voice"),
    call_followup: {
      queue_id: 9,
      since: "2026-12-11T01:00:00+00:00",
      attempts: [],
      contact_number: "",
    },
  }),
];
let urls: string[] = [];

beforeEach(() => {
  urls = [];
  vi.stubGlobal(
    "fetch",
    vi.fn(async (url: string) => {
      urls.push(String(url));
      const state = new URL(String(url), "https://d.example").searchParams.get("state");
      const q = new URL(String(url), "https://d.example").searchParams.get("q");
      const shown =
        q === "zzqx" ? [] : state === "drafts" ? items.filter((i) => i.drafts_waiting) : items;
      return Response.json({
        items: shown,
        counts: { waiting: 1, escalated: 1, drafts: 1, promised: 0, failed: 0, followup: 1 },
        total: shown.length,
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

beforeEach(() => {
  try {
    localStorage.clear();
  } catch {
    /* no storage */
  }
});

describe("Messages: all clients", () => {
  it("clients waiting on AR in their own section first, names readable", async () => {
    show();
    await screen.findByText("Alpha Trading Inc.");
    expect(screen.getByRole("heading", { name: "Needs reply (1)" })).toBeTruthy();
    expect(screen.getByRole("heading", { name: "All conversations" })).toBeTruthy();
    const names = screen
      .getAllByTestId("conv-row")
      .map((r) => within(r).getByTestId("name").textContent);
    expect(names).toEqual(["Alpha Trading Inc.", "Bravo", "Charlie", "Delta", "Echo"]);
  });
  it("each row shows a date, with the full date on hover", async () => {
    show();
    await screen.findByText("Bravo");
    const time = within(screen.getAllByTestId("conv-row")[1]!).getByTestId("when");
    expect(time.getAttribute("title")).toMatch(/2026/);
    expect(time.getAttribute("datetime")).toBe("2026-12-11T01:00:00+00:00");
  });
  it("a stat chip filters to its clients, zero stats are hidden", async () => {
    show();
    await screen.findByText("Bravo");
    expect(screen.queryByRole("button", { name: /promise/i })).toBeNull();
    const chip = screen.getByRole("button", { name: /AI draft to review/ });
    fireEvent.click(chip);
    await screen.findByText("a draft");
    expect(urls.at(-1)).toContain("state=drafts");
    expect(
      screen.getByRole("button", { name: /AI draft to review/ }).getAttribute("aria-pressed"),
    ).toBe("true");
    expect(screen.queryByText("Bravo")).toBeNull();
  });
  it("no second channel filter above the list: the page tabs (All, Email, SMS, ...) choose the channel", async () => {
    show();
    await screen.findByText("Bravo");
    expect(screen.queryByRole("radiogroup", { name: "Channel" })).toBeNull();
    fireEvent.click(screen.getByText("Bravo"));
    expect(screen.getByTestId("panel").getAttribute("data-channel")).toBe(""); // All clients: everything
  });
  it("search says what matched in the messages, and an empty result offers to clear it", async () => {
    show();
    await screen.findByText("…invoice 29092, we paid");
    fireEvent.change(screen.getByRole("searchbox", { name: "Search clients" }), {
      target: { value: "zzqx" },
    });
    await waitFor(() => expect(urls.at(-1)).toContain("q=zzqx"), { timeout: 2000 });
    await screen.findByText(/No clients match/);
    fireEvent.click(screen.getByRole("button", { name: "Clear search" }));
    await screen.findByText("Bravo");
  });
  it("clicking a row marks it selected and opens the conversation beside the list", async () => {
    show();
    fireEvent.click(await screen.findByText("Bravo"));
    expect(screen.getByTestId("panel").textContent).toBe("conversation of Bravo___1");
    const row = screen.getAllByTestId("conv-row")[1]!;
    expect(within(row).getByRole("button").getAttribute("aria-current")).toBe("true");
    fireEvent.click(screen.getByRole("button", { name: "Back to all clients" }));
    expect(screen.queryByTestId("panel")).toBeNull();
  });
  it("a client who wrote last is unread until opened", async () => {
    show();
    await screen.findByText("Delta");
    const delta = () => screen.getAllByTestId("conv-row")[3]!;
    expect(within(delta()).getByLabelText("Unread")).toBeTruthy();
    fireEvent.click(within(delta()).getByRole("button"));
    expect(within(delta()).queryByLabelText("Unread")).toBeNull();
  });
  it("a call follow-up is a calm tag and its own chip, not an escalation", async () => {
    show();
    await screen.findByText("Echo");
    const echo = screen.getAllByTestId("conv-row")[4]!;
    expect(within(echo).getByText("Couldn't reach by phone")).toBeTruthy();
    expect(within(echo).queryByText("Escalated")).toBeNull();
    expect(screen.getByRole("button", { name: "1 Call follow-up" })).toBeTruthy();
  });

  it("the WhatsApp page is this inbox, opened on WhatsApp, from the backend (no n8n)", async () => {
    const wa = (await import("../src/routes/whatsapp")).Route as unknown as {
      component: () => ReactNode;
    };
    render(
      createElement(
        QueryClientProvider,
        { client: new QueryClient({ defaultOptions: { queries: { retry: false } } }) },
        createElement(wa.component),
      ),
    );
    await waitFor(() => expect(urls.some((u) => u.includes("channel=whatsapp"))).toBe(true));
    expect(urls.every((u) => u.startsWith("/api/conversations"))).toBe(true);
    // the conversation opens on WhatsApp only, and its reply box is WhatsApp
    fireEvent.click(await screen.findByText("Bravo"));
    expect(screen.getByTestId("panel").getAttribute("data-channel")).toBe("whatsapp");
  });

  it.each(["sms", "viber"])("the %s page is this inbox, opened on that channel", async (ch) => {
    const page = (await import(`../src/routes/${ch}.tsx`)).Route as unknown as {
      component: () => ReactNode;
    };
    render(
      createElement(
        QueryClientProvider,
        { client: new QueryClient({ defaultOptions: { queries: { retry: false } } }) },
        createElement(page.component),
      ),
    );
    await waitFor(() => expect(urls.some((u) => u.includes(`channel=${ch}`))).toBe(true));
    expect(urls.every((u) => u.startsWith("/api/conversations"))).toBe(true);
  });
});
