// @vitest-environment jsdom
// The Reports page: three sections only — Approval batch reports, Daily report, Weekly report.
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { createElement, type ReactNode } from "react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, fireEvent, render, screen } from "@testing-library/react";

vi.mock("@tanstack/react-router", () => ({
  createFileRoute: () => (opts: Record<string, unknown>) => opts,
  Link: ({ children }: { children: ReactNode }) => createElement("a", null, children),
}));
vi.mock("@/components/AppShell", () => ({
  AppShell: ({ children, subtitle }: { children: ReactNode; subtitle?: string }) =>
    createElement("div", null, createElement("p", null, subtitle), children),
}));
vi.mock("@/components/reports/BatchReports", () => ({
  BatchReports: () => createElement("section", null, "BATCHES"),
}));
const { Route } = await import("../src/routes/reports");
const Page = (Route as unknown as { component: () => ReactNode }).component;

const sum = {
  approvals: { batches: 1, clients: 2, invoices: 3, amount: 3000 },
  texts: { sent: 2, failed: 0, fallback: 0, delivered: 1, by_channel: { viber: 2 } },
  calls: { placed: 2, picked_up: 1, not_reached: 1 },
  replies: { total: 1, by_channel: {} },
  promises: 1,
  escalations: { opened: 0, resolved: 0 },
  collected: { amount: 500, invoices: 1 },
}; // prettier-ignore
const client = (name: string, extra = {}) => ({
  key: name, client: name, approved: true, texts_sent: 1, texts_failed: 0, fallback: false, calls: 1, picked_up: true,
  not_reached: false, replies: 0, promise_date: "", escalated: false, collected: 0, test_account: false, ...extra,
}); // prettier-ignore
let asked: string[] = [];
beforeEach(() => {
  asked = [];
  globalThis.fetch = (async (url: string) => {
    const u = String(url);
    asked.push(u);
    if (u.startsWith("/api/period-report"))
      return new Response(
        JSON.stringify({
          date: "2026-12-11", week_start: "2026-12-07", week_end: "2026-12-13", start: "", end: "",
          summary: sum, previous: sum, actions: [], days: [{ date: "2026-12-07", summary: sum }],
          clients: [client("Alpha", { promise_date: "2026-12-18" }), client("Beta", { picked_up: false, not_reached: true }), client("ZOHO FORM TEST ACCOUNT", { test_account: true })],
        }),
        { status: 200 },
      ); // prettier-ignore
    return new Response("{}", { status: 404 });
  }) as typeof fetch;
});
afterEach(() => cleanup());
const mount = () =>
  render(
    createElement(
      QueryClientProvider,
      { client: new QueryClient({ defaultOptions: { queries: { retry: false } } }) },
      createElement(Page),
    ),
  );

describe("Reports page", () => {
  it("has three sections: Approval batches, Daily report, Weekly report — and no archive", async () => {
    const { container } = mount();
    for (const t of ["Approval batches", "Daily report", "Weekly report"])
      expect(screen.getByRole("tab", { name: t })).toBeTruthy();
    expect(screen.getByText("BATCHES")).toBeTruthy(); // the batches open first
    expect(container.textContent).not.toMatch(/archive/i);
    expect(asked.some((u) => u.includes("daily-run-logs") || u.includes("call-reports"))).toBe(
      false,
    );
  });
  it("Daily report: that day's figures and the clients, with an Excel download", async () => {
    mount();
    fireEvent.click(screen.getByRole("tab", { name: "Daily report" }));
    expect(await screen.findByText("Alpha")).toBeTruthy();
    expect(asked.some((u) => u.includes("kind=daily"))).toBe(true);
    expect(screen.getByRole("button", { name: /Download Excel/ })).toBeTruthy();
    expect(screen.getByText("Promise 2026-12-18")).toBeTruthy();
  });
  it("Weekly report: picked by week (not by day), no day-by-day table, and a client search", async () => {
    mount();
    fireEvent.click(screen.getByRole("tab", { name: "Weekly report" }));
    expect(await screen.findByText("Alpha")).toBeTruthy();
    const week = screen.getByRole("combobox", { name: "Week" }) as HTMLSelectElement;
    expect(week.options[0]!.text).toMatch(/\(this week\)$/);
    expect(week.options[1]!.text).toMatch(/\(last week\)$/);
    expect(screen.queryByRole("columnheader", { name: "Day" })).toBeNull(); // daily figures belong in Daily report
    expect(asked.some((u) => u.includes("kind=weekly"))).toBe(true);
    fireEvent.change(week, { target: { value: week.options[1]!.value } });
    expect(asked.some((u) => u.includes(`kind=weekly&date=${week.options[1]!.value}`))).toBe(true);
    fireEvent.change(await screen.findByPlaceholderText("Find a client…"), {
      target: { value: "bet" },
    });
    expect(screen.queryByText("Alpha")).toBeNull();
    expect(screen.getByText("Beta")).toBeTruthy();
  });
  it("lists the test account like any client, marked (test) (Prince, 17 Dec)", async () => {
    mount();
    fireEvent.click(screen.getByRole("tab", { name: "Daily report" }));
    expect(await screen.findByText("ZOHO FORM TEST ACCOUNT (test)")).toBeTruthy();
  });
});
