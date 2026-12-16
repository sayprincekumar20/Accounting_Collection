// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { createElement, type ReactNode } from "react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, fireEvent, render, screen } from "@testing-library/react";

vi.mock("@tanstack/react-router", () => ({
  createFileRoute: () => (opts: Record<string, unknown>) => ({ ...opts, useSearch: () => ({}), useNavigate: () => () => undefined }),
  Link: ({ children }: { children: ReactNode }) => createElement("a", null, children),
  redirect: () => undefined,
})); // prettier-ignore
const { OtherAccountsContent } = await import("../src/routes/other-accounts");

const CLIENT_ID = "MCSSI___docs3.pc3@metslogistics.com";
const inv = (number: string, balance: number) => ({
  branch: "MCSSI", number, date: "2026-10-08", due: "2026-10-09", amount: balance, balance, status: "OVERDUE", po: "", counter: "",
}); // prettier-ignore
const item = {
  client_id: CLIENT_ID, client_name: "MCSSI", parent_name: "", sales_person: "", ar_owner: "Jhoanna Mauricio", contact_person: "mara dulce",
  phone: "639175048422", email: "docs3.pc3@metslogistics.com", overdue: 600, current: 0, total: 600, branch_count: 1, refreshed_at: "2026-12-10T09:00:00Z",
  invoices: [inv("INV-1", 100), inv("INV-2", 200), inv("INV-3", 300)], internal_account: true, sales_team: true,
}; // prettier-ignore

let latest: Record<string, unknown>[] = [];
let posts: Record<string, unknown>[] = [];

beforeEach(() => {
  latest = [];
  posts = [];
  sessionStorage.setItem("rgf-handler-name", "Prince");
  window.prompt = () => "Prince";
  URL.createObjectURL = vi.fn(() => "blob:preview");
  URL.revokeObjectURL = vi.fn();
  globalThis.fetch = (async (url: string, init?: RequestInit) => {
    const u = String(url);
    if (u === "/api/contact-approvals") return new Response(JSON.stringify({ items: [item] }), { status: 200 });
    if (u === "/api/statements" && init?.method === "POST") {
      posts.push(JSON.parse(String(init.body)));
      return new Response("%PDF-1.4", { status: 200, headers: { "X-Content-Hash": "h".repeat(64) } });
    }
    if (u === "/api/statements") return new Response(JSON.stringify({ mode: "core", latest }), { status: 200 });
    return new Response("{}", { status: 404 });
  }) as typeof fetch; // prettier-ignore
});
afterEach(() => cleanup());

const mount = async () => {
  render(
    createElement(
      QueryClientProvider,
      { client: new QueryClient() },
      createElement(OtherAccountsContent, { section: "internal", onSection: () => undefined }),
    ),
  );
  await screen.findByText("MCSSI");
};

describe("Other accounts: building a statement PDF", () => {
  it("keeps no record of who made a PDF: no saved or confirmed label, and no name is asked", async () => {
    latest = [{ id: 9, client_id: CLIENT_ID, version: 1, confirmed_by: "Prince", confirmed_at: "2026-12-09T01:16:00Z", total: "600" }];
    sessionStorage.clear();
    const prompt = vi.fn(() => "Someone");
    window.prompt = prompt;
    await mount();
    fireEvent.click(await screen.findByText("Preview statement"));
    await screen.findByTitle("Statement preview");
    expect(prompt).not.toHaveBeenCalled();
    expect(screen.queryByText(/saved|confirmed/i)).toBeNull();
  }); // prettier-ignore

  it("hides the schedule and credit lines when Zoho has nothing for them", async () => {
    await mount();
    expect(screen.queryByText(/Collection schedule/)).toBeNull();
    expect(screen.queryByText(/not on file/)).toBeNull();
  });

  it("invoices are ticked in the invoice table, as on the Overdue tab, and only the ticked ones go into the PDF (Prince, 16 Dec)", async () => {
    await mount();
    expect(screen.queryByRole("button", { name: /Invoices in PDF/ })).toBeNull(); // no separate dropdown any more
    fireEvent.click(await screen.findByRole("button", { name: "Show 3 invoice(s)" }));
    fireEvent.click(screen.getByLabelText("Send invoice INV-2"));
    expect(screen.getByText("2 of 3 invoices selected · PHP 400.00 in the PDF")).toBeTruthy();
    fireEvent.click(screen.getByText("Preview statement"));
    await screen.findByTitle("Statement preview");
    expect(posts[0]).toMatchObject({
      action: "preview",
      client_id: CLIENT_ID,
      excluded_invoices: ["INV-2"],
    });
  });

  it("with every invoice unticked there is no PDF to preview until one is ticked again", async () => {
    await mount();
    fireEvent.click(await screen.findByRole("button", { name: "Show 3 invoice(s)" }));
    for (const n of ["INV-1", "INV-2", "INV-3"])
      fireEvent.click(screen.getByLabelText(`Send invoice ${n}`));
    expect(screen.queryByText("Preview statement")).toBeNull();
    expect(screen.getByText("Tick at least one invoice to build the PDF")).toBeTruthy();
    fireEvent.click(screen.getByLabelText("Send invoice INV-3"));
    expect(screen.getByText("Preview statement")).toBeTruthy();
  });

  it("the preview window only previews and downloads: nothing to save or confirm", async () => {
    await mount();
    fireEvent.click(await screen.findByText("Preview statement"));
    expect(await screen.findByText("Download PDF")).toBeTruthy();
    expect(screen.queryByText("Save this PDF")).toBeNull();
    expect(screen.queryByText("Confirm this PDF")).toBeNull();
  });
});
