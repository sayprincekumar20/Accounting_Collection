// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { createElement, type ReactNode } from "react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, render, screen, within } from "@testing-library/react";

vi.mock("@tanstack/react-router", () => ({
  createFileRoute: () => (opts: Record<string, unknown>) => ({
    ...opts,
    useParams: () => ({ clientId: "GERDTMANS FOOD STORE___639178070008" }),
  }),
  Link: ({ children }: { children: ReactNode }) =>
    createElement("a", { href: "/clients" }, children),
  notFound: () => new Error("not found"),
}));
vi.mock("@/components/AppShell", () => ({
  AppShell: ({
    children,
    title,
    actions,
  }: {
    children: ReactNode;
    title: string;
    actions?: ReactNode;
  }) => createElement("div", null, createElement("h1", null, title), actions, children),
}));
vi.mock("@/components/conversation/ConversationView", () => ({
  ConversationView: (p: { tabs?: string }) => createElement("div", null, `activity tabs=${p.tabs}`),
}));
vi.mock("@/components/collections/StatementHistory", () => ({ StatementHistory: () => null }));
const { Route } = await import("../src/routes/clients.$clientId");
const Page = (Route as unknown as { component: () => ReactNode }).component;

const ID = "GERDTMANS FOOD STORE___639178070008";
beforeEach(() => {
  sessionStorage.setItem("rgf-clients-search", "?sort=amount&dir=desc");
  vi.stubGlobal(
    "fetch",
    vi.fn(async (url: string) => {
      const u = String(url);
      if (u.startsWith("/api/clients-list"))
        return Response.json({
          clients: [
            {
              client_id: ID,
              client_name: "GERDTMANS FOOD STORE",
              parent_name: "",
              contact_person: "Daniel Gerdtman",
              email: "",
              phone: "09178070008",
              collection_amount: 192580.9,
              due_date: "2099-12-25",
              status: "ACTIVE",
              invoice_numbers: "33481",
              credit_terms: "Net 15",
              credit_limit: null,
            },
          ],
        });
      if (u.startsWith("/api/reminder-queue-list"))
        return Response.json({
          queue: [
            {
              queue_id: "1",
              client_id: ID,
              preferred_channel: "SMS",
              queue_status: "WAITING_APPROVAL",
              collection_amount: 0,
              sent_date: "",
            },
          ],
        });
      if (u.startsWith("/api/client-snapshot"))
        return Response.json({
          found: true,
          client_id: ID,
          client_name: "GERDTMANS FOOD STORE",
          ar_owner: "",
          credit_terms: "Net 15",
          credit_limit: null,
          collection_schedule: "",
          approved_this_cycle: false,
          promise: null,
          open_escalations: 0,
          invoices: [
            {
              branch: "",
              number: "33481",
              due: "2099-12-25",
              balance: 192580.9,
              status: "OVERDUE",
            },
          ],
        });
      return Response.json({});
    }),
  );
});
afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

describe("Client page", () => {
  it("shows the account on the side and the activity in one timeline", async () => {
    render(
      createElement(
        QueryClientProvider,
        { client: new QueryClient({ defaultOptions: { queries: { retry: false } } }) },
        createElement(Page),
      ),
    );
    expect(
      await screen.findByRole("heading", { level: 1, name: "Gerdtmans Food Store" }),
    ).toBeTruthy();
    expect(screen.getByRole("link", { name: "Clients" }).getAttribute("href")).toBe(
      "/clients?sort=amount&dir=desc",
    );
    expect(screen.getByText("activity tabs=kind")).toBeTruthy();
    const side = screen.getByRole("complementary", { name: "Account" });
    expect(within(side).getAllByText("PHP 192,580.90").length).toBeGreaterThan(0);
    expect(within(side).getByText("Net 15")).toBeTruthy();
    expect(within(side).getByText("Not on file")).toBeTruthy();
    expect(within(side).getByRole("link", { name: "Add email" })).toBeTruthy();
    expect(within(side).getByText("Pending approval")).toBeTruthy();
    expect(within(side).queryByText(/PHP 0\.00/)).toBeNull();
    expect(screen.getByText("Not approved this week")).toBeTruthy();
    expect(screen.getByRole("button", { name: "Contact" })).toBeTruthy();
  });
});
