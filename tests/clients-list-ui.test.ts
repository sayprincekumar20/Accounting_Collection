// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { createElement, type ReactNode } from "react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";

const navigate = vi.fn();
vi.mock("@tanstack/react-router", () => ({
  createFileRoute: () => (opts: Record<string, unknown>) => ({ ...opts }),
  Link: ({ children, params }: { children: ReactNode; params?: { clientId: string } }) =>
    createElement("a", { href: `/clients/${params?.clientId ?? ""}` }, children),
  useNavigate: () => navigate,
}));
vi.mock("@/components/AppShell", () => ({
  AppShell: ({
    children,
    actions,
    subtitle,
  }: {
    children: ReactNode;
    actions?: ReactNode;
    subtitle?: string;
  }) => createElement("div", null, createElement("p", null, subtitle), actions, children),
}));
const { Route } = await import("../src/routes/clients.index");
const Page = (Route as unknown as { component: () => ReactNode }).component;

const today = new Date(Date.now() + 8 * 3600000).toISOString().slice(0, 10);
const daysAgo = (n: number) =>
  new Date(Date.parse(today) - n * 86400000).toISOString().slice(0, 10);
const client = (id: string, over: Record<string, unknown>) => ({
  client_id: `${id}___1`,
  client_name: id,
  parent_name: "",
  contact_person: "",
  email: "",
  phone: "09171234567",
  collection_amount: 1000,
  overdue_total: 1000,
  due_date: daysAgo(10),
  invoice_numbers: "",
  status: "ACTIVE",
  ...over,
});
const clients = [
  client("Small Late", {
    collection_amount: 500,
    overdue_total: 500,
    due_date: daysAgo(400),
    invoice_numbers: "INV-77",
    contact_person: "Rosa Cruz",
    sales_person: "DAN WILSON",
    credit_terms: "Net 30",
    ar_owner: "ARCHIE CRUZ",
  }),
  client("BIG RECENT", {
    collection_amount: 2144317.76,
    overdue_total: 2144317.76,
    due_date: daysAgo(5),
  }),
  client("Not Yet Due", { collection_amount: 9000, overdue_total: 0, due_date: daysAgo(-14) }),
  client("No Phone", {
    phone: "",
    email: "",
    contact_person: "Ana Binalot",
    invoice_numbers: "29092",
  }),
];
const queue = [
  { client_id: "BIG RECENT___1", queue_status: "WAITING_APPROVAL", trigger_source: "engine" },
];

beforeEach(() => {
  navigate.mockReset();
  window.history.replaceState(null, "", "/clients");
  vi.stubGlobal(
    "fetch",
    vi.fn(async (url: string) => {
      const u = String(url);
      if (u.startsWith("/api/clients-list")) return Response.json({ clients });
      if (u.startsWith("/api/reminder-queue-list")) return Response.json({ queue });
      if (u.startsWith("/api/engine-fix"))
        return Response.json({
          items: [
            {
              code: "NO_CONTACT",
              label: "No Accounting or Primary contact",
              how_to_fix: "Tag a contact as Accounting in Zoho CRM.",
              chain: "",
              payer_name: "SMALL LATE",
              detail: "INV-77",
            },
          ],
        });
      return Response.json({ mode: "n8n" });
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
const names = () => screen.getAllByTestId("row-name").map((n) => n.textContent);

describe("Clients list", () => {
  it("puts the oldest debt first, then the biggest, with totals on top", async () => {
    show();
    await screen.findAllByText("Small Late");
    expect(names()).toEqual(["Small Late", "No Phone", "Big Recent", "Not Yet Due"]);
    const strip = screen.getByRole("region", { name: "Totals" });
    expect(within(strip).getByText("PHP 2,145,817.76")).toBeTruthy();
    expect(within(strip).getByRole("button", { name: /^90\+ days/ }).textContent).toContain(
      "1 client",
    );
    expect(within(strip).getByRole("button", { name: /Pending approval/ }).textContent).toContain(
      "1",
    );
    expect(within(strip).getByRole("button", { name: /No contact channel/ }).textContent).toContain(
      "1",
    );
  });
  it("sorts by a column and keeps the choice in the address", async () => {
    show();
    await screen.findAllByText("Small Late");
    fireEvent.click(screen.getByRole("button", { name: /^Total outstanding/ }));
    expect(names()[0]).toBe("Big Recent");
    expect(window.location.search).toContain("sort=amount");
    expect(
      screen.getByRole("columnheader", { name: /^Total outstanding/ }).getAttribute("aria-sort"),
    ).toBe("descending");
  });
  it("a total filters the list, shows as a removable chip, and Clear all resets", async () => {
    show();
    await screen.findAllByText("Small Late");
    fireEvent.click(screen.getByRole("button", { name: /Pending approval/ }));
    expect(names()).toEqual(["Big Recent"]);
    expect(window.location.search).toContain("status=awaiting");
    fireEvent.click(screen.getByRole("button", { name: "Remove filter: Pending approval" }));
    expect(names()).toHaveLength(4);
  });
  it("opens with the filters in the address and says why a row matched", async () => {
    window.history.replaceState(null, "", "/clients?q=binalot");
    show();
    await screen.findAllByText("No Phone");
    expect(names()).toEqual(["No Phone"]);
    expect(screen.getAllByText("Contact: Ana Binalot").length).toBeGreaterThan(0);
  });
  it("an empty result says what was searched and offers a way out", async () => {
    window.history.replaceState(null, "", "/clients?q=zzqx");
    show();
    await screen.findAllByText(/No clients match “zzqx”/);
    fireEvent.click(screen.getAllByRole("button", { name: "Clear search" })[0]!);
    await waitFor(() => expect(names()).toHaveLength(4));
  });
  it("reminder status, aging and channels read plainly", async () => {
    show();
    await screen.findAllByText("Small Late");
    const big = screen.getAllByTestId("client-row")[2]!;
    expect(within(big).getByText("Pending approval")).toBeTruthy();
    expect(within(big).getByText("5 days overdue")).toBeTruthy();
    // all of this client's balance is overdue: the amount shows under Overdue and under Total outstanding
    expect(within(big).getAllByText("PHP 2,144,317.76")).toHaveLength(2);
    expect(within(big).getByText("SMS")).toBeTruthy();
    const none = screen.getAllByTestId("client-row")[1]!;
    expect(within(none).getByText("No contact channel")).toBeTruthy();
  });
  it("a client the engine cannot reach says why, from the engine's own check of Zoho", async () => {
    show();
    await screen.findAllByText("Small Late");
    const row = screen.getAllByTestId("client-row")[0]!;
    await waitFor(() => expect(within(row).getByText("Missing contact details")).toBeTruthy());
    expect(row.textContent).toContain(
      "No Accounting or Primary contact. Tag a contact as Accounting in Zoho CRM.",
    );
    const select = screen.getByLabelText("Reminder status") as HTMLSelectElement;
    expect([...select.options].map((o) => o.text)).toEqual([
      "Any reminder status",
      "Pending approval (1)",
      "Missing contact details (2)",
      "Not contacted (by rule) (1)",
    ]);
  });
  it("clicking a row opens the client", async () => {
    show();
    await screen.findAllByText("Small Late");
    fireEvent.click(within(screen.getAllByTestId("client-row")[0]!).getByText("400 days overdue"));
    expect(navigate).toHaveBeenCalledWith({
      to: "/clients/$clientId",
      params: { clientId: "Small Late___1" },
    });
  });
  it("shows only the salesperson under the client name", async () => {
    show();
    await screen.findAllByText("Small Late");
    const row = screen.getAllByTestId("client-row")[0]!;
    expect(within(row).getByText("Sales: DAN WILSON")).toBeTruthy();
    for (const gone of ["Rosa Cruz", "Net 30", "ARCHIE CRUZ"])
      expect(row.textContent).not.toContain(gone);
  });
  it("has a card for each client for phones", async () => {
    show();
    await screen.findAllByText("Small Late");
    expect(screen.getAllByTestId("client-card")).toHaveLength(4);
  });
});
