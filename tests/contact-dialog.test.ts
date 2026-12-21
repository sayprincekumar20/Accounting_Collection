// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { createElement } from "react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { ContactClientDialog } from "../src/components/collections/ContactClientDialog";
import { CallAgainButton } from "../src/components/collections/CallAgainButton";

const client = {
  client_id: "102 IZAKAYA___639108278710",
  client_name: "102 IZAKAYA",
  contact_person: "Mira",
  email: "acct@izakaya.ph",
  phone: "639108278710",
};
let posts: { url: string; body: Record<string, unknown> }[] = [];
const inv = (number: string, balance: number, status = "OVERDUE") => ({
  number, branch: "102 IZAKAYA", due_date: "2026-11-01", balance, status, selected: true,
}); // prettier-ignore
let preview: Record<string, unknown> = {};
let sendReply: { status: number; body: Record<string, unknown> } = { status: 200, body: {} };
let viberConvs: unknown[] = [];
const json = (b: unknown, status = 200) =>
  new Response(JSON.stringify(b), { status, headers: { "Content-Type": "application/json" } });

beforeEach(() => {
  preview = {
    client_name: "102 IZAKAYA", contact_person: "Mira", phone: "639108278710", email: "acct@izakaya.ph",
    invoices: [inv("33013", 2000), inv("33051", 1500.5)], total: 3500.5, overdue: 3500.5, warnings: [], can_call_now: true,
  }; // prettier-ignore
  sendReply = { status: 200, body: { result: "SENT", message: "SMS sent." } };
  posts = [];
  viberConvs = [];
  sessionStorage.clear();
  window.prompt = () => "Tester";
  globalThis.fetch = (async (url: string, init?: RequestInit) => {
    const u = String(url);
    if (init?.method === "POST") {
      const body = JSON.parse(String(init.body)) as Record<string, unknown>;
      if (u.includes("manual-contact") && body["action"] !== "send") return json(preview);
      posts.push({ url: u, body });
      if (u.includes("manual-contact")) return json(sendReply.body, sendReply.status);
      if (u.includes("call-now"))
        return json({ ok: true, reply: "Calling 102 IZAKAYA now (Grace)." });
      return json({ ok: true });
    }
    if (u.includes("viber-conversations")) return json({ conversations: viberConvs });
    if (u.includes("sms-conversations")) return json({ conversations: [] });
    if (u.includes("/api/conversations?channel=whatsapp"))
      return json({ items: [{ client_id: client.client_id, company_key: "102 izakaya", last: { at: "2026-12-15T01:00:00Z", text: "Paid na po" } }] }); // prettier-ignore
    if (u.includes("gmail-threads-list"))
      return json({
        threads: [
          {
            thread_id: "T9",
            client_id: "102 IZAKAYA___acct@izakaya.ph",
            lastMessageAt: "2026-11-12T05:01:00Z",
            lastMessagePreview: "SOA attached",
          },
        ],
      });
    return json({}, 404);
  }) as typeof fetch;
});
afterEach(() => cleanup());

const mount = (c = client) =>
  render(
    createElement(
      QueryClientProvider,
      { client: new QueryClient() },
      createElement(ContactClientDialog, { client: c, onClose: () => {} }),
    ),
  );

describe("Contact dialog (Clients module)", () => {
  it("disables the channels the client cannot be reached on, and says why", () => {
    mount({ ...client, email: "", phone: "63915453708" });
    for (const name of ["Viber", "SMS", "WhatsApp", "Email", "Call"])
      expect(screen.getByRole("button", { name: new RegExp(`^${name}$`) })).toHaveProperty(
        "disabled",
        true,
      );
    expect(document.body.textContent).toContain("no email on file");
    expect(document.body.textContent).toContain("phone number is not a valid PH mobile");
  });

  it("Viber with an existing conversation: link opens it on the Viber page", async () => {
    viberConvs = [
      {
        client_id: "639108278710",
        lastMessageAt: "2026-11-12T05:03:00Z",
        messages: [{ content: "Hi Mira" }],
      },
    ];
    mount();
    fireEvent.click(screen.getByRole("button", { name: /^Viber$/ }));
    const link = await screen.findByRole("link", { name: "Open the conversation" });
    expect(link.getAttribute("href")).toBe("/viber?open=639108278710");
    expect(document.body.textContent).toContain("Hi Mira");
  });

  it("Viber without a conversation: the first message can be sent from the dialog", async () => {
    mount();
    fireEvent.click(screen.getByRole("button", { name: /^Viber$/ }));
    await screen.findByText(/No Viber conversation with this client yet/);
    fireEvent.change(screen.getByLabelText("Message"), { target: { value: "Hello from AR" } });
    fireEvent.click(screen.getByRole("button", { name: /Send Viber/ }));
    await screen.findByText(/Sent\./);
    expect(posts[0]).toEqual({
      url: "/api/viber-send",
      body: {
        phone: "639108278710",
        message: "Hello from AR",
        clientId: client.client_id,
        sent_by: "Tester",
      },
    });
  });

  it("Email: opens the client's most recent thread", async () => {
    mount();
    fireEvent.click(screen.getByRole("button", { name: /^Email$/ }));
    const link = await screen.findByRole("link", { name: "Open the conversation" });
    expect(link.getAttribute("href")).toBe("/email?open=T9");
  });

  it("WhatsApp: the free-text box is not offered (WhatsApp rule); the reminder above uses the template", async () => {
    mount();
    fireEvent.click(screen.getByRole("button", { name: /^WhatsApp$/ }));
    await screen.findByText(/reply from the conversation/);
    expect(
      (await screen.findByRole("link", { name: "Open the conversation" })).getAttribute("href"),
    ).toContain("/whatsapp");
    expect(document.body.textContent).toContain("Paid na po");
    expect(screen.queryByLabelText("Message")).toBeNull();
    expect(await screen.findByRole("button", { name: "Review" })).toBeTruthy();
  });
});

describe("Manual reminder from Contact (review, then send)", () => {
  it("lists every open invoice ticked, and unticking one changes the total", async () => {
    mount();
    fireEvent.click(screen.getByRole("button", { name: /^SMS$/ }));
    expect(await screen.findByText("2 of 2 invoices ·")).toBeTruthy();
    fireEvent.click(screen.getByLabelText("Include invoice 33013"));
    expect(document.body.textContent).toContain("1 of 2 invoices");
    expect(document.body.textContent).toContain("PHP 1,500.50");
  });

  it("the review shows customer, channel, invoices and total; sending posts the unticked invoices and the name", async () => {
    mount();
    fireEvent.click(screen.getByRole("button", { name: /^SMS$/ }));
    fireEvent.click(await screen.findByLabelText("Include invoice 33013"));
    fireEvent.click(screen.getByRole("button", { name: "Review" }));
    const review = screen.getByLabelText("Review before sending");
    expect(review.textContent).toContain("102 IZAKAYA");
    expect(review.textContent).toContain("SMS to 639108278710");
    expect(review.textContent).toContain("33051");
    expect(review.textContent).not.toContain("33013");
    expect(review.textContent).toContain("PHP 1,500.50");
    expect(posts).toHaveLength(0); // nothing is sent before the confirmation
    fireEvent.click(screen.getByRole("button", { name: "Send SMS now" }));
    await screen.findByText("SMS sent.");
    expect(posts).toEqual([
      {
        url: "/api/manual-contact",
        body: {
          client_id: client.client_id, action: "send", channel: "sms", excluded_invoices: ["33013"],
          confirm_warnings: false, sent_by: "Tester",
        },
      },
    ]); // prettier-ignore
  });

  it("an open promise is shown as a warning and must be ticked before sending", async () => {
    preview = {
      ...preview,
      warnings: [{ kind: "promise", text: "Open promise to pay by 2026-12-24" }],
    };
    mount();
    fireEvent.click(screen.getByRole("button", { name: /^Viber$/ }));
    fireEvent.click(await screen.findByRole("button", { name: "Review" }));
    expect(document.body.textContent).toContain("Open promise to pay by 2026-12-24");
    const sendBtn = screen.getByRole("button", { name: "Send Viber now" });
    expect(sendBtn).toHaveProperty("disabled", true);
    fireEvent.click(screen.getByLabelText(/want to send anyway/));
    fireEvent.click(sendBtn);
    await waitFor(() => expect(posts).toHaveLength(1));
    expect(posts[0]!.body["confirm_warnings"]).toBe(true);
  });

  it("Call: Grace calls about the ticked invoices after the review, at any time", async () => {
    sendReply = {
      status: 200,
      body: { result: "STARTED", message: "Grace is calling the client now." },
    };
    preview = { ...preview, can_call_now: false }; // ignored: manual calls follow no calling hours
    mount();
    fireEvent.click(screen.getByRole("button", { name: /^Call$/ }));
    expect(document.body.textContent).not.toContain("Grace only calls");
    fireEvent.click(await screen.findByRole("button", { name: "Review" }));
    expect(document.body.textContent).toContain("Call with Grace to 639108278710");
    fireEvent.click(screen.getByRole("button", { name: "Call now" }));
    await screen.findByText("Grace is calling the client now.");
    expect(posts[0]!.body["channel"]).toBe("voice");
  });

  it("when the backend refuses, the reason is shown and nothing is claimed as sent", async () => {
    sendReply = {
      status: 409,
      body: { error: "Not sent: global kill switch is on", code: "KILL_ALL" },
    };
    mount();
    fireEvent.click(screen.getByRole("button", { name: /^Email$/ }));
    fireEvent.click(await screen.findByRole("button", { name: "Review" }));
    fireEvent.click(screen.getByRole("button", { name: "Send Email now" }));
    expect(await screen.findByText("Not sent: global kill switch is on")).toBeTruthy();
    expect(document.body.textContent).not.toContain("It is in the client's timeline");
  });
});

describe("Call again button", () => {
  const mountBtn = () =>
    render(
      createElement(
        QueryClientProvider,
        { client: new QueryClient() },
        createElement(CallAgainButton, {
          clientId: client.client_id,
          clientName: client.client_name,
        }),
      ),
    );
  it("needs a second click to confirm; Cancel places nothing", () => {
    mountBtn();
    fireEvent.click(screen.getByRole("button", { name: /Call again/ }));
    fireEvent.click(screen.getByRole("button", { name: "Cancel" }));
    expect(posts).toHaveLength(0);
  });
  it("confirm calls /api/call-now with the client and the person's name, and shows the result", async () => {
    mountBtn();
    fireEvent.click(screen.getByRole("button", { name: /Call again/ }));
    fireEvent.click(screen.getByRole("button", { name: /Call 102 IZAKAYA\?/ }));
    await screen.findByText(/Calling 102 IZAKAYA now/);
    expect(posts).toEqual([
      { url: "/api/call-now", body: { client_id: client.client_id, requested_by: "Tester" } },
    ]);
  });
});
