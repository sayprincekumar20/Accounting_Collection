// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { createElement, type ReactNode } from "react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";

vi.mock("@/components/collections/ReplyComposer", () => ({
  ReplyComposer: (p: { channel: string; clientId?: string; prefill?: string; draftId?: number }) =>
    createElement(
      "div",
      { "data-testid": "composer" },
      `${p.channel}|${p.clientId}|${p.prefill ?? ""}|${p.draftId ?? ""}`,
    ),
}));
const { ConversationView } = await import("../src/components/conversation/ConversationView");

const ev = (over: Record<string, unknown>) => ({
  at: "2026-12-10T02:00:00+00:00",
  kind: "client",
  channel: "viber",
  author: "client",
  text: "",
  status: "received",
  ref: String(Math.random()),
  detail: {},
  ...over,
});
const timeline = {
  client_id: "ZOHO FORM TEST ACCOUNT___1",
  events: [
    ev({
      kind: "reminder",
      author: "reminder",
      text: "Hello, your balance is PHP 116.44",
      status: "sent",
      detail: { statement_version: 3 },
    }),
    ev({ kind: "client", text: "We paid already" }),
    ev({ kind: "ai", author: "ai", text: "Thanks, checking", status: "sent" }),
    ev({
      kind: "ai_draft",
      author: "ai",
      text: "Draft answer here",
      status: "waiting",
      detail: { draft_id: 7 },
    }),
    ev({
      kind: "promise",
      author: "ai",
      text: "Promise to pay by 2026-12-17",
      status: "cancelled",
    }),
    ev({
      kind: "escalation",
      author: "ai",
      text: "Payment claim",
      status: "resolved",
      ref: "R1",
      detail: { ar_note: "Checked with bank" },
    }),
    ev({
      kind: "ar",
      author: "ar",
      text: "\n\n[Attached: soa.pdf]",
      status: "sent",
      detail: { sent_by: "Joanna" },
    }),
    ev({
      kind: "call",
      channel: "voice",
      author: "grace",
      text: "Grace: hello",
      status: "received",
    }),
    ev({
      kind: "client",
      channel: "email",
      text: "Email from client",
      at: "2026-12-11T02:00:00+00:00",
    }),
  ],
  now: {
    active_promise: null,
    holds: 0,
    open_escalations: 0,
    drafts_waiting: 1,
    waiting_since: null,
    last_failed_send: null,
  },
};

beforeEach(() => {
  vi.stubGlobal(
    "fetch",
    vi.fn(async () => Response.json(timeline)),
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
      createElement(ConversationView, {
        clientId: "ZOHO FORM TEST ACCOUNT___1",
        phone: "09171234567",
        email: "pk@x.co",
      }),
    ),
  );

describe("ConversationView", () => {
  it("labels who wrote each entry and its status", async () => {
    show();
    await screen.findByText("We paid already");
    for (const label of [
      "Reminder",
      "Client",
      "AI answer",
      "AI draft",
      "AR · Joanna",
      "Grace",
      "Escalation",
      "Promise",
    ])
      expect(screen.getAllByText(label, { exact: false }).length).toBeGreaterThan(0);
    expect(screen.getByText("Cancelled")).toBeTruthy();
    expect(screen.getByText("Resolved")).toBeTruthy();
    expect(screen.getByText("Checked with bank", { exact: false })).toBeTruthy();
    expect(screen.getByText("SOA v3", { exact: false })).toBeTruthy();
  });
  it("a file-only message shows the file and no empty bubble", async () => {
    show();
    await screen.findByText("soa.pdf");
    const bubbles = document.querySelectorAll("[data-bubble]");
    for (const b of bubbles) expect(b.textContent?.trim()).not.toBe("");
  });
  it("the channel filter hides other channels", async () => {
    show();
    await screen.findByText("Email from client");
    fireEvent.click(screen.getByRole("button", { name: "Viber" }));
    expect(screen.queryByText("Email from client")).toBeNull();
    expect(screen.getByText("We paid already")).toBeTruthy();
  });
  it("Use as reply puts the draft in the composer", async () => {
    show();
    await screen.findByText("Draft answer here");
    fireEvent.click(screen.getByRole("button", { name: "Use as reply" }));
    await waitFor(() =>
      expect(screen.getByTestId("composer").textContent).toBe(
        "viber|ZOHO FORM TEST ACCOUNT___1|Draft answer here|7",
      ),
    );
  });
});
