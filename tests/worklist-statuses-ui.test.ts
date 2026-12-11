// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { createElement, type ReactNode } from "react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";

vi.mock("@/components/conversation/ConversationView", () => ({
  ConversationView: (p: { clientId: string }) =>
    createElement("div", null, `conversation of ${p.clientId}`),
}));
vi.mock("@/components/collections/ClientInvoices", () => ({
  ClientInvoices: (p: { clientId: string }) =>
    createElement("div", null, `invoices of ${p.clientId}`),
}));
vi.mock("@/components/collections/IssueTools", () => ({ IssueTools: () => null }));
const { WorklistContent } = await import("../src/routes/worklist");

const item = (entry_id: string, status: string, extra: Record<string, unknown> = {}) => ({
  entry_id,
  client_id: `${entry_id} Co___1`,
  client_name: `${entry_id} Co`,
  contact_person: "",
  email: "",
  phone: "",
  ar_owner: "",
  sales_person: "",
  balance: 100,
  channel: "EMAIL",
  reason: `Reason ${entry_id}`,
  ref: entry_id,
  recorded_at: "2026-12-10T01:00:00Z",
  status,
  handled_by: "",
  handled_at: "",
  ar_note: "",
  message: "",
  type: "Dispute",
  automatic: false,
  ...extra,
});
let items = [
  item("A", "OPEN"),
  item("B", "IN_PROGRESS"),
  item("C", "WAITING_FOR_CUSTOMER"),
  item("D", "DONE", { resolved_by: "Mae", handled_by: "Joanna", ar_note: "Payment found" }),
];
let posted: Record<string, unknown>[] = [];
let qc: QueryClient;

beforeEach(() => {
  posted = [];
  sessionStorage.setItem("rgf-handler-name", "Joanna");
  vi.stubGlobal(
    "fetch",
    vi.fn(async (url: string, init?: RequestInit) => {
      if (String(url) === "/api/worklist" && init?.method === "POST") {
        const b = JSON.parse(String(init.body));
        posted.push(b);
        items = items.map((i) => (i.entry_id === b.entry_id ? { ...i, status: b.status } : i));
        return Response.json({ ok: true });
      }
      return Response.json({ items });
    }),
  );
  vi.stubGlobal("prompt", () => "done");
});
afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
  items = items.map((i) => (i.entry_id === "A" ? { ...i, status: "OPEN" } : i));
});
const show = () => {
  qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(createElement(QueryClientProvider, { client: qc }, createElement(WorklistContent)));
};
const shown = () => screen.queryAllByText(/^Reason /).map((n) => n.textContent);

describe("Escalation statuses", () => {
  it("lists every unresolved case by default and keeps resolved ones under Resolved", async () => {
    show();
    await screen.findByText("Reason A");
    expect(shown()).toEqual(["Reason A", "Reason B", "Reason C"]);
    expect(screen.getAllByText("Waiting for customer").length).toBeGreaterThan(0);
    fireEvent.change(screen.getByRole("combobox", { name: "Status" }), {
      target: { value: "DONE" },
    });
    expect(shown()).toEqual(["Reason D"]);
    expect(screen.getByText(/Resolved by Mae/)).toBeTruthy();
  });
  it("AR can set Waiting for customer", async () => {
    show();
    await screen.findByText("Reason A");
    const row = screen.getByText("Reason A").closest("li")!;
    fireEvent.click(within(row).getByRole("button", { name: "Waiting for customer" }));
    await waitFor(() =>
      expect(posted[0]).toMatchObject({ entry_id: "A", status: "WAITING_FOR_CUSTOMER" }),
    );
  });
  it("resolving refreshes every page's data, not only this list", async () => {
    show();
    await screen.findByText("Reason A");
    const spy = vi.spyOn(qc, "invalidateQueries");
    fireEvent.click(
      within(screen.getByText("Reason A").closest("li")!).getByRole("button", { name: "Resolve" }),
    );
    await waitFor(() => expect(posted[0]).toMatchObject({ entry_id: "A", status: "DONE" }));
    await waitFor(() => expect(spy).toHaveBeenCalledWith());
    await waitFor(() => expect(shown()).toEqual(["Reason B", "Reason C"]));
  });
  it("shows the client's conversation and invoices with the case", async () => {
    show();
    await screen.findByText("Reason A");
    fireEvent.click(
      within(screen.getByText("Reason A").closest("li")!).getByText(/Conversation and invoices/),
    );
    expect(screen.getByText("conversation of A Co___1")).toBeTruthy();
    expect(screen.getByText("invoices of A Co___1")).toBeTruthy();
  });
});
