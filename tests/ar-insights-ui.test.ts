// @vitest-environment jsdom
// The AR summary on the Overview reads cleanly: real numbers where a value was missing, singular words for one,
// one money format, and no legend for a series that is not there (Overview review, 16 Dec).
import { afterEach, describe, expect, it, vi } from "vitest";
import { createElement } from "react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, render, screen } from "@testing-library/react";
import { ArInsights } from "../src/components/collections/ArInsights";

// The chart library measures its box; the test browser has no ResizeObserver.
globalThis.ResizeObserver ??= class {
  observe() {}
  unobserve() {}
  disconnect() {}
} as unknown as typeof ResizeObserver;

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

const insights = {
  today: "2026-12-16",
  aging: [{ bucket: "Current", amount: 1000, promised: 0, invoices: 1 }],
  pipeline: { this_week: { clients: 1, amount: 1500 }, next_week: { clients: 0, amount: 0 }, kept: 0, broken: 0 },
  escalations: [{ type: "Paid claim", open: 0, in_progress: 0, done: 2, avg_open_hours: 0, avg_resolve_hours: 15 }],
  avg_resolve_hours: 26,
  funnel: [],
  top_overdue: [{ client_id: "A___1", client_name: "A Co", overdue: 3088000, total: 3088000, oldest_days: 1, promised: false }],
}; // prettier-ignore

const show = () => {
  vi.stubGlobal(
    "fetch",
    vi.fn(async () => Response.json(insights)),
  );
  render(
    createElement(QueryClientProvider, { client: new QueryClient() }, createElement(ArInsights)),
  );
};

describe("AR summary on the Overview", () => {
  it("escalations show the average time to resolve, overall and per type", async () => {
    show();
    expect(await screen.findByText(/average time to resolve 26 h/)).toBeTruthy();
    expect(screen.getByText("Time to resolve")).toBeTruthy();
    expect(screen.getByText("15 h")).toBeTruthy();
  });
  it("says 1 client and 1 day, never client(s) or 1 days", async () => {
    show();
    await screen.findByText("A Co");
    expect(screen.getByText("1 client")).toBeTruthy();
    expect(screen.getByText("1 day")).toBeTruthy();
    expect(document.body.textContent).not.toMatch(/client\(s\)|1 days/);
  });
  it("writes money one way, with centavos, and keeps PHP with the number", async () => {
    show();
    const cells = await screen.findAllByText("PHP 3,088,000.00"); // overdue and total
    expect(cells.every((c) => c.className.includes("whitespace-nowrap"))).toBe(true);
    expect(screen.getByText("PHP 1,500.00")).toBeTruthy();
  });
});
