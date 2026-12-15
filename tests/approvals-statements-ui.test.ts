// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { createElement, type ReactNode } from "react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";

vi.mock("@tanstack/react-router", () => ({
  createFileRoute: () => (opts: Record<string, unknown>) => ({ ...opts, useSearch: () => ({}) }),
  Link: ({ children }: { children: ReactNode }) => createElement("a", null, children),
  redirect: () => undefined,
}));
vi.mock("@/components/AppShell", () => ({
  AppShell: ({ children, actions }: { children: ReactNode; actions?: ReactNode }) =>
    createElement("div", null, actions, children),
}));
const { Route } = await import("../src/routes/approvals");
const Page = (Route as unknown as { component: () => ReactNode }).component;

const CLIENT_ID = "ZOHO FORM TEST ACCOUNT___pk8543264@gmail.com";
const inv = (number: string, balance: number) => ({
  branch: "ZOHO FORM TEST ACCOUNT", number, date: "2026-10-08", due: "2026-10-09", amount: balance, balance, status: "OVERDUE", po: "", counter: "", excluded: false,
}); // prettier-ignore
const client = (over: Record<string, unknown> = {}) => ({
  client_id: CLIENT_ID, client_name: "ZOHO FORM TEST ACCOUNT", parent_name: "", sales_person: "", ar_owner: "DEXTER", contact_person: "Rishi TEST",
  phone: "639173249458", email: "pk8543264@gmail.com", overdue: 311.12, current: 0, total: 311.12, due_date: "", promise_until: "", ar_handoff_until: "",
  refreshed_at: "2026-11-30T07:00:00Z", invoices: [inv("TEst", 10), inv("test sampleee", 1.12), inv("ONGOING TEST", 300)], approved: false, approved_by: "",
  approved_at: "", approval_note: "", branch_count: 1, multibranch: false, sales_team: true, approval_expired: false, text_this_cycle: false,
  call_this_cycle: false, last_text_at: "", last_text_channel: "", last_text_source: "", last_call_at: "", last_call_source: "", last_call_result: "", ...over,
}); // prettier-ignore

let mode = "off";
let latest: Record<string, unknown>[] = [];
let items: Record<string, unknown>[] = [];
let posts: Record<string, unknown>[] = [];
let confirmStatus = 200;

beforeEach(() => {
  mode = "off";
  latest = [];
  items = [
    client({ approved: true, approved_by: "Prince", approved_at: new Date().toISOString() }),
  ];
  posts = [];
  confirmStatus = 200;
  sessionStorage.setItem("rgf-handler-name", "Prince");
  window.prompt = () => "Prince";
  URL.createObjectURL = vi.fn(() => "blob:preview");
  URL.revokeObjectURL = vi.fn();
  globalThis.fetch = (async (url: string, init?: RequestInit) => {
    const u = String(url);
    if (u === "/api/contact-approvals")
      return new Response(JSON.stringify({ items }), { status: 200 });
    if (u === "/api/statements" && init?.method === "POST") {
      const body = JSON.parse(String(init.body));
      posts.push(body);
      if (body.action === "preview")
        return new Response("%PDF-1.4", {
          status: 200,
          headers: { "X-Content-Hash": "h".repeat(64), "Content-Type": "application/pdf" },
        });
      if (confirmStatus === 409)
        return new Response(JSON.stringify({ error: "changed" }), { status: 409 });
      return new Response(JSON.stringify({ ok: true, version: 1 }), { status: 200 });
    }
    if (u === "/api/statements")
      return new Response(JSON.stringify({ mode, latest }), { status: 200 });
    return new Response("{}", { status: 404 });
  }) as typeof fetch;
});
afterEach(() => cleanup());

const mount = async () => {
  render(createElement(QueryClientProvider, { client: new QueryClient() }, createElement(Page)));
  fireEvent.change(await screen.findByLabelText("Status"), { target: { value: "APPROVED" } });
  await screen.findByText("ZOHO FORM TEST ACCOUNT");
};

describe("Collection Approvals: statement preview and confirmation", () => {
  it("while the backend cannot answer there are no statement buttons at all", async () => {
    await mount();
    await new Promise((r) => setTimeout(r, 50));
    expect(screen.queryByText("Preview statement")).toBeNull();
    expect(screen.queryByText(/PDF not confirmed/)).toBeNull();
  });

  it("the preview is made for the invoices that are ticked right now", async () => {
    mode = "core";
    await mount();
    fireEvent.click(await screen.findByText("Show 3 invoice(s)"));
    fireEvent.click(screen.getByLabelText("Send invoice ONGOING TEST"));
    fireEvent.click(await screen.findByText("Preview statement"));
    await screen.findByTitle("Statement preview");
    expect(posts[0]!["excluded_invoices"]).toEqual(["ONGOING TEST"]);
  });

  it("in core an approved client shows 'not confirmed', and confirming sends the hash of what was previewed", async () => {
    mode = "core";
    await mount();
    expect(await screen.findByText("PDF not confirmed yet")).toBeTruthy();
    fireEvent.click(screen.getByText("Preview statement"));
    fireEvent.click(await screen.findByText("Confirm this PDF"));
    expect(await screen.findByText("Confirmed as version 1.")).toBeTruthy();
    expect(posts[1]).toMatchObject({
      action: "confirm",
      client_id: CLIENT_ID,
      approved_by: "Prince",
      expected_hash: "h".repeat(64),
    });
  });

  it("an approved client shows the PDF its texts and calls carry, and it opens that exact file", async () => {
    mode = "core";
    latest = [
      {
        id: 42,
        client_id: CLIENT_ID,
        version: 2,
        confirmed_by: "Ana",
        confirmed_at: "2026-12-11T05:38:00Z",
        total: "116.44",
        as_of: "12/11/2026",
      },
    ];
    await mount();
    const link = await screen.findByText(/PDF for texts and calls:/);
    expect(link.textContent).not.toContain("v2");
    expect(link.textContent).toContain("As of 12/11/2026");
    expect(link.textContent).toContain("PHP 116.44");
    expect(link.textContent).toContain("approved by Ana, Dec 11");
    expect(link.closest("a")!.getAttribute("href")).toBe("/api/statements?file=42");
    expect(screen.queryByText("PDF not confirmed yet")).toBeNull();
  });

  it("if the invoices changed after the preview, the new preview is shown and must be checked and confirmed again", async () => {
    mode = "core";
    await mount();
    fireEvent.click(await screen.findByText("Preview statement"));
    confirmStatus = 409;
    fireEvent.click(await screen.findByText("Confirm this PDF"));
    expect(await screen.findByText(/The invoices changed after the preview was made/)).toBeTruthy();
    await waitFor(() => expect(posts.filter((p) => p["action"] === "preview")).toHaveLength(2));
    expect(await screen.findByText("Confirm this PDF")).toBeTruthy();
  });

  it("next to the current PDF, the last one approved before this week is shown and opens that file", async () => {
    mode = "core";
    latest = [
      {
        id: 6, client_id: CLIENT_ID, version: 3, confirmed_by: "prince", confirmed_at: "2026-12-14T08:18:00Z", total: "116.44", as_of: "12/14/2026",
        previous: { id: 4, client_id: CLIENT_ID, version: 2, confirmed_by: "Ana", confirmed_at: "2026-12-11T05:38:00Z", total: "166.44", as_of: "12/11/2026" },
      },
    ]; // prettier-ignore
    await mount();
    const prev = await screen.findByText(/Previous PDF:/);
    expect(prev.textContent).toContain("As of 12/11/2026");
    expect(prev.textContent).toContain("PHP 166.44");
    expect(prev.textContent).toContain("approved by Ana, Dec 11");
    expect(prev.closest("a")!.getAttribute("href")).toBe("/api/statements?file=4");
    expect(
      screen
        .getByText(/PDF for texts and calls:/)
        .closest("a")!
        .getAttribute("href"),
    ).toBe("/api/statements?file=6");
  });

  it("a client not approved this week still shows its previous PDF", async () => {
    mode = "core";
    items = [client()];
    const old = { id: 4, client_id: CLIENT_ID, version: 2, confirmed_by: "Ana", confirmed_at: "2026-12-11T05:38:00Z", total: "166.44", as_of: "12/11/2026" }; // prettier-ignore
    latest = [{ ...old, previous: old }];
    render(createElement(QueryClientProvider, { client: new QueryClient() }, createElement(Page)));
    expect((await screen.findByText(/Previous PDF:/)).closest("a")!.getAttribute("href")).toBe(
      "/api/statements?file=4",
    );
    expect(screen.queryByText(/PDF for texts and calls:/)).toBeNull();
  });

  it("a client that is not approved yet can be previewed but not confirmed", async () => {
    mode = "core";
    items = [client()];
    render(createElement(QueryClientProvider, { client: new QueryClient() }, createElement(Page)));
    await screen.findByText("ZOHO FORM TEST ACCOUNT");
    fireEvent.click(await screen.findByText("Preview statement"));
    await screen.findByTitle("Statement preview");
    expect(screen.queryByText("Confirm this PDF")).toBeNull();
    expect(screen.queryByText(/PDF not confirmed/)).toBeNull();
  });
});
