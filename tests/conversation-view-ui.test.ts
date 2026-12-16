// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { createElement, type ReactNode } from "react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";

vi.mock("@/components/collections/ReplyComposer", () => ({
  ReplyComposer: (p: {
    channel: string;
    clientId?: string;
    prefill?: string;
    draftId?: number;
    threadId?: string;
    subject?: string;
    lastClientMessageAt?: string;
    templateClientId?: string;
  }) =>
    createElement(
      "div",
      {
        "data-testid": "composer",
        "data-thread": `${p.threadId ?? ""}|${p.subject ?? ""}`,
        "data-wa": `${p.lastClientMessageAt ?? ""}|${p.templateClientId ?? ""}`,
      },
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
    fireEvent.click(screen.getByRole("tab", { name: "Viber" }));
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
  it("folds quoted email text, and replies on the email thread with Re: subject", async () => {
    const quotedEmail = ev({
      channel: "email",
      text: "Paid na po.\n\nOn Tue, 10 Dec 2026 at 9:00 AM AR <ar@x.co> wrote:\n> old text",
      detail: { subject: "RE: Statement of account", thread_id: "t-9" },
      at: "2026-12-11T03:00:00+00:00",
    });
    vi.stubGlobal(
      "fetch",
      vi.fn(async () =>
        Response.json({
          ...timeline,
          events: [...timeline.events, quotedEmail],
          now: { ...timeline.now, open_escalations: 2 },
        }),
      ),
    );
    show();
    await screen.findByText("Paid na po.");
    expect(screen.queryByText(/old text/)).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "Show quoted text" }));
    expect(screen.getByText(/old text/)).toBeTruthy();
    expect(screen.getByText(/2 open escalations/)).toBeTruthy();
    expect(screen.getByTestId("composer").getAttribute("data-thread")).toBe(
      "t-9|Re: Statement of account",
    );
  });
  it("an automatic Not reached alert is a note, not an escalation", async () => {
    const alert = ev({
      kind: "alert",
      author: "system",
      channel: "voice",
      text: "Not reached by phone (call and retry unanswered)",
      status: "open",
      ref: "R2",
    });
    vi.stubGlobal(
      "fetch",
      vi.fn(async () => Response.json({ ...timeline, events: [alert] })),
    );
    show();
    await screen.findByText(/call and retry unanswered/);
    expect(screen.getByText("Not reached")).toBeTruthy();
    expect(screen.queryByText("Escalation")).toBeNull();
    expect(screen.queryByText("Open")).toBeNull();
  });
  it("two unanswered calls: a friendly follow-up with Call manually, Call again and the call history", async () => {
    const attempts = [
      { at: "2026-12-10T04:00:00+00:00", outcome: "NOT_REACHED", why: "customer-did-not-answer" },
      { at: "2026-12-10T06:00:00+00:00", outcome: "NOT_REACHED", why: "voicemail" },
    ];
    const follow = ev({
      kind: "followup",
      author: "system",
      channel: "voice",
      status: "open",
      text: "Grace tried calling this customer twice, but there was no answer. You can try contacting the customer manually.",
      detail: { queue_id: 42, attempts, contact_number: "09171234567" },
    });
    const calls: { url: string; body: Record<string, unknown> }[] = [];
    vi.stubGlobal(
      "fetch",
      vi.fn(async (url: string, init?: RequestInit) => {
        if (init?.method === "POST")
          calls.push({ url: String(url), body: JSON.parse(String(init.body)) });
        return Response.json({
          ...timeline,
          events: [follow],
          now: {
            ...timeline.now,
            call_followup: {
              queue_id: 42,
              since: follow.at,
              attempts,
              contact_number: "09171234567",
            },
          },
        });
      }),
    );
    sessionStorage.setItem("rgf-handler-name", "Joanna");
    show();
    await screen.findByText(/Grace tried calling this customer twice/);
    expect(screen.queryByText("Escalation")).toBeNull();
    expect(screen.getByRole("link", { name: "Call manually" }).getAttribute("href")).toBe(
      "tel:09171234567",
    );
    fireEvent.click(screen.getByRole("button", { name: "Call history" }));
    expect(screen.getByText(/voicemail/)).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Ask Grace to call again" }));
    await waitFor(() =>
      expect(calls[0]).toEqual({
        url: "/api/engine",
        body: { action: "call-again", id: 42, who: "Joanna" },
      }),
    );
    fireEvent.click(screen.getByRole("button", { name: "Log a manual call" }));
    fireEvent.click(screen.getByRole("radio", { name: "Promised to pay" }));
    fireEvent.change(screen.getByLabelText("Promised date"), { target: { value: "2026-12-18" } });
    fireEvent.change(screen.getByLabelText("Note"), { target: { value: "Will pay Friday" } });
    fireEvent.click(screen.getByRole("button", { name: "Save call" }));
    await waitFor(() =>
      expect(calls[1]).toEqual({
        url: "/api/client-conversation",
        body: {
          action: "manual-call",
          client_id: "ZOHO FORM TEST ACCOUNT___1",
          outcome: "promised",
          promise_date: "2026-12-18",
          note: "Will pay Friday",
          by: "Joanna",
        },
      }),
    );
  });

  it("WhatsApp replies know the client's 24-hour window and can send the approved template", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(async () =>
        Response.json({
          ...timeline,
          events: [
            ...timeline.events,
            ev({
              kind: "client",
              channel: "whatsapp",
              text: "Hi",
              at: "2026-12-14T02:00:00+00:00",
            }),
            ev({
              kind: "ar",
              channel: "whatsapp",
              author: "ar",
              text: "Hello",
              at: "2026-12-14T02:30:00+00:00",
            }),
          ],
        }),
      ),
    );
    show();
    await screen.findByText("We paid already");
    fireEvent.click(screen.getByRole("tab", { name: "WhatsApp" }));
    const composer = await screen.findByTestId("composer");
    expect(composer.textContent?.startsWith("whatsapp|")).toBe(true);
    expect(composer.getAttribute("data-wa")).toBe(
      "2026-12-14T02:00:00+00:00|ZOHO FORM TEST ACCOUNT___1",
    );
  });
});

describe("Cancel promise (timeline)", () => {
  it("an open promise can be cancelled after a confirmation, with the person's name", async () => {
    const posts: { url: string; body: unknown }[] = [];
    const open = {
      ...timeline,
      events: [
        ev({
          kind: "promise",
          author: "ai",
          text: "Promise to pay by 2026-12-24",
          status: "open",
          ref: "p12",
        }),
      ],
    };
    sessionStorage.clear();
    window.prompt = () => "Ana";
    vi.stubGlobal(
      "fetch",
      vi.fn(async (url: string, init?: RequestInit) => {
        if (init?.method === "POST") {
          posts.push({ url, body: JSON.parse(String(init.body)) });
          return Response.json({ id: 12, status: "cancelled" });
        }
        return Response.json(open);
      }),
    );
    show();
    fireEvent.click(await screen.findByRole("button", { name: "Cancel promise" }));
    expect(posts).toHaveLength(0);
    fireEvent.click(screen.getByRole("button", { name: "Yes, cancel it" }));
    await waitFor(() => expect(posts).toHaveLength(1));
    expect(posts[0]).toEqual({ url: "/api/promise-cancel", body: { id: 12, cancelled_by: "Ana" } });
  });

  it("a cancelled or kept promise has no Cancel button", async () => {
    show();
    await screen.findByText("Promise to pay by 2026-12-17");
    expect(screen.queryByRole("button", { name: "Cancel promise" })).toBeNull();
  });
});

describe("Opened from a channel tab (Messages, 16 Dec)", () => {
  const open = (onlyChannel: string, data: unknown = timeline) => {
    vi.stubGlobal(
      "fetch",
      vi.fn(async () => Response.json(data)),
    );
    return render(
      createElement(
        QueryClientProvider,
        { client: new QueryClient({ defaultOptions: { queries: { retry: false } } }) },
        createElement(ConversationView, {
          clientId: "ZOHO FORM TEST ACCOUNT___1",
          phone: "09171234567",
          email: "pk@x.co",
          pane: true,
          onlyChannel,
        }),
      ),
    );
  };

  it("WhatsApp shows only WhatsApp and replies on WhatsApp even when the client last wrote by email", async () => {
    const wa = {
      ...timeline,
      events: [
        ev({ kind: "client", channel: "whatsapp", text: "can i pay half now?" }),
        ev({ kind: "client", channel: "email", text: "Email from client", at: "2026-12-11T02:00:00+00:00" }),
      ],
    }; // prettier-ignore
    open("whatsapp", wa);
    await screen.findByText("can i pay half now?");
    expect(screen.queryByText("Email from client")).toBeNull();
    expect(screen.getByTestId("composer").textContent).toMatch(/^whatsapp\|/);
    expect(screen.getByText(/Showing WhatsApp only · 1 item on other channels/)).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Show everything" }));
    expect(await screen.findByText("Email from client")).toBeTruthy();
    expect(screen.getByTestId("composer").textContent).toMatch(/^whatsapp\|/); // still replies on WhatsApp
  });

  it("held-back AI drafts are hidden until asked for, and a repeated one is shown once", async () => {
    const held = (t: string) => ev({ kind: "ai_draft", author: "ai", text: t, status: "held" });
    const data = {
      ...timeline,
      events: [ev({ text: "hello" }), held("Same answer"), held("Same answer")],
    };
    open("viber", data);
    await screen.findByText("hello");
    expect(screen.queryByText("Same answer")).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "Show 2 held-back AI drafts" }));
    expect(screen.getAllByText("Same answer")).toHaveLength(1);
  });

  it("a long call transcript shows its first lines, the rest on request", async () => {
    const lines = ["AI: Hi Rishi", "User: Hello", ...Array.from({ length: 12 }, (_, i) => `User: line ${i} of a long call`), "[Call ended: customer-ended-call]"]; // prettier-ignore
    const data = {
      ...timeline,
      events: [ev({ kind: "call", channel: "voice", author: "grace", text: lines.join("\n") })],
    };
    open("", data);
    await screen.findByText(/AI: Hi Rishi/);
    expect(document.body.textContent).not.toContain("line 5 of a long call");
    expect(document.body.textContent).toContain("[Call ended: customer-ended-call]");
    fireEvent.click(screen.getByRole("button", { name: /Show full transcript/ }));
    expect(document.body.textContent).toContain("line 5 of a long call");
  });
});
