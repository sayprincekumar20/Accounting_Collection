// @vitest-environment jsdom
// The Overview page as an AR manager reads it: this week's figures from the backend, each source on its own.
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { createElement, type ReactNode } from "react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, fireEvent, render, screen } from "@testing-library/react";

vi.mock("@tanstack/react-router", () => ({
  createFileRoute: () => (opts: Record<string, unknown>) => opts,
  Link: ({ children, to }: { children: ReactNode; to: string }) => createElement("a", { href: to }, children),
})); // prettier-ignore
vi.mock("@/components/AppShell", () => ({
  AppShell: ({ children, subtitle }: { children: ReactNode; subtitle?: string }) =>
    createElement("div", null, createElement("p", null, subtitle), children),
}));
vi.mock("@/components/collections/ArInsights", () => ({ ArInsights: () => null }));
const { Route } = await import("../src/routes/index");
const Page = (Route as unknown as { component: () => ReactNode }).component;

const sum = (x: number) => ({
  approvals: { batches: 1, clients: x, invoices: 2, amount: 1000 * x },
  texts: { sent: x, failed: 0, fallback: 0, delivered: 0, by_channel: {} },
  calls: { placed: x, picked_up: 1, not_reached: 0 },
  replies: { total: 2, by_channel: {} },
  promises: x,
  escalations: { opened: 0, resolved: 0 },
  collected: { amount: 600 * x, invoices: x },
}); // prettier-ignore
let broken = "";
let withTest = false;
beforeEach(() => {
  broken = "";
  withTest = false;
  sessionStorage.clear();
  globalThis.fetch = (async (url: string) => {
    const u = String(url);
    if (broken && u.includes(broken)) return new Response("<html>502</html>", { status: 502 });
    const j = (b: unknown) => new Response(JSON.stringify(b), { status: 200 });
    if (u.startsWith("/api/clients-list") && withTest)
      return j({ clients: [{ client_id: "A", client_name: "Alpha", collection_amount: 1000, overdue_total: 400 }, { client_id: "B", client_name: "Beta", collection_amount: 1000, overdue_total: 0 }, { client_id: "ZOHO FORM TEST ACCOUNT___t@x.ph", client_name: "ZOHO FORM TEST ACCOUNT", collection_amount: 116.44, overdue_total: 116.44 }] }); // prettier-ignore
    if (u.startsWith("/api/clients-list"))
      return j({ clients: [{ client_id: "A", client_name: "Alpha", collection_amount: 1000, overdue_total: 400 }, { client_id: "B", client_name: "Beta", collection_amount: 1000, overdue_total: 0 }] }); // prettier-ignore
    if (u.startsWith("/api/reminder-queue-list"))
      return j({ queue: [
        { client_id: "A", client_name: "Alpha", kind: "TEXT", queue_status: "PENDING", collection_amount: 1000 },
        { client_id: "A", client_name: "Alpha", kind: "CALL", queue_status: "WAITING_SCHEDULE", collection_amount: 1000 },
        { client_id: "B", client_name: "Beta", kind: "TEXT", queue_status: "WAITING_APPROVAL", collection_amount: 1000 },
      ] }); // prettier-ignore
    if (u.startsWith("/api/period-report"))
      return j({
        week_start: "2026-12-07",
        week_end: "2026-12-13",
        summary: sum(4),
        previous: sum(2),
        clients: [
          { client: "Alpha", replies: 2, test_account: false },
          { client: "Beta", replies: 0, test_account: false },
        ],
        days: [],
      });
    if (u.startsWith("/api/engine?view=status"))
      return j({ blocked: true, blocked_by: ["OUTBOUND_LOCKED"] });
    if (u.startsWith("/api/engine?view=plan"))
      return j({ week_start: "2026-12-07", days: [{ date: new Date(Date.now() + 8 * 3600000).toISOString().slice(0, 10), clients: [{ client: "Alpha", planned_by: "default", text: "PENDING", call: "WAITING_SCHEDULE" }] }], no_day_left: [] }); // prettier-ignore
    if (u.startsWith("/api/channel-counters"))
      return j({ daily_limit: 100, counters: [
        { channel: "email", date: new Date(Date.now() + 8 * 3600000).toISOString().slice(0, 10), sent_count: 2, daily_limit: 100 },
        { channel: "sms", date: "2026-01-01", sent_count: 9, daily_limit: 100 },
      ] }); // prettier-ignore
    if (u.startsWith("/api/promise-history"))
      return j({ promises: [
        { client_name: "Cancelled Co", channel: "SMS", reason: "payment_promise", promise_date: "2026-12-24", status: "cancelled", recorded_at: "2026-12-15T01:00:00Z" },
        ...(withTest ? [{ client_name: "ZOHO FORM TEST ACCOUNT", channel: "SMS", reason: "payment_promise", promise_date: "2026-12-19", status: "open", recorded_at: "2026-12-15T02:00:00Z" }] : []),
        { client_name: "Old Promise Co", channel: "VOICE", reason: "payment_promise", promise_date: "2026-12-05", status: "open", recorded_at: new Date(Date.now() - 12 * 864e5).toISOString() },
        { client_name: "Old Promise Co", channel: "VOICE", reason: "payment_promise", promise_date: "2026-12-05", status: "open", recorded_at: new Date(Date.now() - 12 * 864e5).toISOString() },
        { client_name: "Ancient Promise Co", channel: "EMAIL", reason: "payment_promise", promise_date: "2026-10-30", status: "broken", recorded_at: new Date(Date.now() - 45 * 864e5).toISOString() },
        { client_name: "Real Promise Co", channel: "SMS", reason: "payment_promise", promise_date: new Date(Date.now() + 5 * 864e5).toISOString().slice(0, 10), status: "open", recorded_at: new Date(Date.now() - 2 * 864e5).toISOString() },
      ] }); // prettier-ignore
    if (u.startsWith("/api/conversations?channel=whatsapp"))
      return j({ items: [{ client_id: "W___1", client_name: "Whisky Bar", last: { at: "2026-12-15T01:00:00Z", channel: "whatsapp", author: "client", text: "Paid na po", status: "received" } }] }); // prettier-ignore
    if (u.startsWith("/api/contact-approvals"))
      return j({ items: [
        { client_id: "A", client_name: "Alpha", overdue: 400, current: 600, total: 1000, multibranch: false, sales_team: true },
        { client_id: "B", client_name: "Beta", overdue: 0, current: 1000, total: 1000, multibranch: false, sales_team: true },
      ] }); // prettier-ignore
    if (u.startsWith("/api/gmail-threads-list"))
      return j({ threads: [{ client_name: "Gamma Co", lastMessagePreview: "Will pay Friday  On Wed, 16 Dec 2026, Rare <someone.personal@gmail.com> wrote: > Hi", lastDirection: "inbound", lastMessageAt: new Date().toISOString() }] }); // prettier-ignore
    if (u.startsWith("/api/whatsapp-conversations"))
      return new Response("Not found", { status: 404 });
    return j({});
  }) as typeof fetch;
});
afterEach(() => cleanup());

const mount = () =>
  render(createElement(QueryClientProvider, { client: new QueryClient() }, createElement(Page)));

describe("Overview", () => {
  it("shows this week from the backend: approved, contacted, waiting, promises, collected, sending status", async () => {
    mount();
    expect(await screen.findByText("Approved this week")).toBeTruthy();
    expect(screen.getByText("Collected this week")).toBeTruthy();
    expect((await screen.findAllByText("PHP 2,400.00")).length).toBeGreaterThan(0); // collected this week (card and table)
    expect(screen.getByText(/last week PHP 1,200\.00/)).toBeTruthy();
    expect(screen.getByText("Sending")).toBeTruthy();
    expect(screen.getByText("Locked")).toBeTruthy();
    expect(screen.getByText("Waiting to be contacted")).toBeTruthy();
    expect(screen.getAllByText(/Week of Dec 7 – Dec 13/).length).toBeGreaterThan(0);
  });
  it("counts the overdue share and leaves out the n8n-era cards", async () => {
    mount();
    await screen.findByText("Approved this week");
    expect(await screen.findByText(/20% of outstanding/)).toBeTruthy();
    expect(screen.queryByText(/n8n/)).toBeNull();
    expect(screen.queryByText("Contacted manually today")).toBeNull();
    expect(screen.queryByText("Daily run summary")).toBeNull();
  });
  it("Total outstanding explains itself: Overdue, Current only, 5+ branches and Other accounts (Prince, 16 Dec)", async () => {
    mount();
    const box = await screen.findByRole("group", { name: "Total outstanding breakdown" });
    expect(box.textContent).toContain("Overdue");
    expect((await screen.findAllByText("1 client · PHP 1,000.00")).length).toBe(2); // Alpha overdue, Beta current only
    expect(box.textContent).toContain("Current only");
    expect(box.textContent).toContain("5+ branches (PDF only)");
    expect(box.textContent).toContain("Other accounts");
  });
  it("counts the test account like any other client (Prince, 17 Dec)", async () => {
    withTest = true;
    mount();
    await screen.findByText("Approved this week");
    expect((await screen.findAllByText("PHP 2,116.44")).length).toBeGreaterThan(0);
    // the breakdown shows how the total is built: Overdue + Not yet due = Total outstanding
    const box = screen.getByRole("group", { name: "Total outstanding breakdown" });
    expect(box.textContent).toContain("+ Not yet due");
    expect(box.textContent).toContain("= Total outstanding"); // total outstanding with the test account
    expect(screen.getByText(/3 accounts with unpaid invoices/)).toBeTruthy();
    expect((await screen.findAllByText(/ZOHO FORM TEST ACCOUNT/i)).length).toBeGreaterThan(0);
  });
  it("says which cards ignore the filters when a filter is on (Prince, 16 Dec)", async () => {
    sessionStorage.setItem(
      "rgf-log-filters:overview",
      JSON.stringify({ q: "Alpha", status: "all", range: "all", source: "all" }),
    );
    mount();
    await screen.findByText("Approved this week");
    expect(
      (await screen.findAllByText(/all clients, filters not applied/)).length,
    ).toBeGreaterThanOrEqual(3);
    sessionStorage.clear();
  });
  it("says nothing about filters when none is on", async () => {
    mount();
    await screen.findByText("Approved this week");
    expect(screen.queryByText(/filters not applied/)).toBeNull();
  });
  it("channel activity counts today's weekly reminders only, with the limit even when nothing was sent (Prince, 16 Dec)", async () => {
    mount();
    expect(await screen.findByText("2 reminders sent today · daily limit 100")).toBeTruthy(); // email
    expect(screen.getAllByText("0 reminders sent today · daily limit 100").length).toBe(4); // sms (old day), viber, whatsapp, voice
    expect(screen.getByText(/Weekly reminders only/)).toBeTruthy();
  });
  it("Recent payment promises keeps the last 30 days (Overview review, 16 Dec)", async () => {
    mount();
    expect(await screen.findByText("Real Promise Co")).toBeTruthy();
    expect(screen.queryByText("Ancient Promise Co")).toBeNull();
  });
  it("reads plainly: messages from clients, 1 call, what is shown (Overview review, 16 Dec)", async () => {
    mount();
    expect(await screen.findByText(/2 messages from 1 client/)).toBeTruthy();
    expect(screen.getByText(/Showing \d+ of \d+ messages/)).toBeTruthy();
    expect(document.body.textContent).not.toMatch(/\b1 calls\b|client\(s\)/);
  });
  it("the Total outstanding breakdown also opens on a tap (phones have no hover)", async () => {
    mount();
    const card = await screen.findByRole("button", { name: /Total outstanding/ });
    expect(card.getAttribute("aria-expanded")).toBe("false");
    fireEvent.click(card);
    expect(card.getAttribute("aria-expanded")).toBe("true");
  });
  it("email previews leave out the quoted earlier message and its addresses", async () => {
    mount();
    expect(await screen.findByText(/Will pay Friday/)).toBeTruthy();
    expect(document.body.textContent).not.toContain("someone.personal@gmail.com");
  });
  it("due today lists the clients of today's plan", async () => {
    mount();
    expect(await screen.findByText("Due today")).toBeTruthy();
    expect(await screen.findByText("Alpha")).toBeTruthy();
  });
  it("one source that fails does not blank the page: the rest shows and says what is missing", async () => {
    broken = "/api/period-report";
    mount();
    expect(
      await screen.findByText(/Some figures could not be loaded: this week's report/),
    ).toBeTruthy();
    expect(screen.getAllByText("PHP 2,000.00").length).toBeGreaterThan(0); // total outstanding still shown
    expect(screen.queryByText("Could not load overview data.")).toBeNull();
  });

  it("Latest communications includes WhatsApp, read from the backend's inbox", async () => {
    mount();
    expect(await screen.findByText(/Paid na po/)).toBeTruthy();
    expect(screen.getByText("Whisky Bar")).toBeTruthy();
  });

  it("Recent payment promises leaves out cancelled ones", async () => {
    mount();
    expect(await screen.findByText("Real Promise Co")).toBeTruthy();
    expect(screen.queryByText("Cancelled Co")).toBeNull();
  });
  it("Recent payment promises shows each client once and marks a promise past its date (Prince, 16 Dec)", async () => {
    mount();
    expect((await screen.findAllByText("Old Promise Co")).length).toBe(1);
    expect(screen.getByText(/Past due/)).toBeTruthy();
  });
});
