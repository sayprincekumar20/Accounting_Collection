// @vitest-environment jsdom
// The Reports page as an AR manager reads it: this week's report first, batches next, the n8n archive last.
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { createElement, type ReactNode } from "react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, render, screen } from "@testing-library/react";

vi.mock("@tanstack/react-router", () => ({
  createFileRoute: () => (opts: Record<string, unknown>) => opts,
  Link: ({ children }: { children: ReactNode }) => createElement("a", null, children),
}));
vi.mock("@/components/AppShell", () => ({
  AppShell: ({ children, subtitle }: { children: ReactNode; subtitle?: string }) =>
    createElement("div", null, createElement("p", null, subtitle), children),
}));
vi.mock("@/components/reports/PeriodReports", () => ({
  PeriodReports: () => createElement("section", { "data-testid": "period" }, "Daily and weekly reports"),
})); // prettier-ignore
vi.mock("@/components/reports/BatchReports", () => ({
  BatchReports: () => createElement("section", { "data-testid": "batch" }, "Batch reports"),
}));
const { Route } = await import("../src/routes/reports");
const Page = (Route as unknown as { component: () => ReactNode }).component;

let runsFail = false;
beforeEach(() => {
  runsFail = false;
  globalThis.fetch = (async (url: string) => {
    const u = String(url);
    if (u === "/api/daily-run-logs")
      return runsFail
        ? new Response("{}", { status: 500 })
        : new Response(JSON.stringify({ runs: [{ run_date: "2026-12-07", total_processed: 5, total_outstanding: 100, email_queued: 1, sms_queued: 0, viber_queued: 1, voice_queued: 1, skipped_cooldown: 0, skipped_multibranch: 0, skipped_salesperson: 0, no_contact_count: 0, no_contact_amount: 0, no_contact_details: [], email_only_count: 0, email_only_amount: 0, email_only_details: [], recorded: { no_contact: true, email_only: true, sms: true, voice: true }, results: { emails_sent: 0, sms_sent: 0, whatsapp_sent: 0, calls_placed: 0, calls_failed: 0, retries: 0, cliq_call_sends: 0, client_replies: 0, clients_replied: 0, ai_replies: 0, promises: 0, escalations: 0 } }] }), { status: 200 }); // prettier-ignore
    if (u === "/api/call-reports")
      return new Response(JSON.stringify({ reports: [] }), { status: 200 });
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
  it("puts the daily / weekly report first and the batch reports next", async () => {
    const { container } = mount();
    const order = [...container.querySelectorAll("section, h2, [data-panel-title]")].map((e) => e.textContent);
    expect(order[0]).toContain("Daily and weekly reports");
    expect(order[1]).toContain("Batch reports");
  }); // prettier-ignore
  it("drops the old n8n run cards (queued, skipped, cooldown, /call sends)", async () => {
    mount();
    await screen.findByText(/Queue builds/);
    expect(screen.queryByText("Clients processed")).toBeNull();
    expect(screen.queryByText("What happened in this cycle")).toBeNull();
    expect(screen.queryByText(/from \/call/)).toBeNull();
  });
  it("an archive that cannot load says so in its own panel; the reports above still show", async () => {
    runsFail = true;
    mount();
    expect(await screen.findByText(/The queue build archive could not be loaded/)).toBeTruthy();
    expect(screen.getByTestId("period")).toBeTruthy();
    expect(screen.queryByText("Could not load run logs.")).toBeNull();
  });
});
