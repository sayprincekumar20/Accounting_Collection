// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { createElement } from "react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";

vi.mock("@/components/collections/IssueTools", () => ({ IssueTools: () => null }));
const { NotificationsContent } = await import("../src/routes/notifications");

const alert = (
  id: number,
  severity: string,
  title: string,
  extra: Record<string, unknown> = {},
) => ({
  id,
  key: `k${id}`,
  severity,
  category: "health",
  title,
  detail: `${title} detail`,
  affected: "",
  suggested_fix: "",
  first_seen: "2026-12-14T00:30:00+00:00",
  last_seen: "2026-12-14T01:00:00+00:00",
  occurrences: 3,
  resolved_at: null,
  resolved_by: "",
  ...extra,
});
let posted: Record<string, unknown>[] = [];
beforeEach(() => {
  posted = [];
  sessionStorage.setItem("rgf-handler-name", "Joanna");
  vi.stubGlobal(
    "fetch",
    vi.fn(async (url: string, init?: RequestInit) => {
      const u = String(url);
      if (init?.method === "POST") {
        posted.push(JSON.parse(String(init.body)));
        return Response.json({ ok: true });
      }
      if (u.includes("view=alerts") && u.includes("status=resolved"))
        return Response.json({
          configured: true,
          items: [
            alert(9, "warning", "Twilio balance is low", {
              resolved_by: "Mae",
              resolved_at: "2026-12-13T02:00:00+00:00",
            }),
          ],
        });
      if (u.includes("view=alerts"))
        return Response.json({
          configured: true,
          items: [
            alert(1, "urgent", "SMS phone looks offline", {
              affected: "Telerivet phone PH1",
              suggested_fix: "Open the Telerivet Gateway app on the phone.",
            }),
            alert(2, "info", "Weekly AR report is ready", { category: "weekly_report" }),
          ],
        });
      if (u.startsWith("/api/notifications"))
        return Response.json({
          items: [
            {
              id: "n1",
              at: "2026-11-01T00:00:00Z",
              kind: "Error",
              title: "System",
              summary: "Old n8n failure",
              message: "",
              status: "DONE",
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
const show = () =>
  render(
    createElement(
      QueryClientProvider,
      { client: new QueryClient({ defaultOptions: { queries: { retry: false } } }) },
      createElement(NotificationsContent),
    ),
  );

describe("System notifications", () => {
  it("shows the backend's live alerts, urgent first, with what is affected and how to fix it", async () => {
    show();
    const card = (await screen.findByText("SMS phone looks offline")).closest("li")!;
    expect(within(card).getByText("Urgent")).toBeTruthy();
    expect(within(card).getByText(/Telerivet phone PH1/)).toBeTruthy();
    expect(within(card).getByText(/Open the Telerivet Gateway app/)).toBeTruthy();
    expect(within(card).getByText(/seen 3 times/)).toBeTruthy();
    expect(screen.getByText("Weekly AR report is ready")).toBeTruthy();
    expect(screen.queryByText("Old n8n failure")).toBeNull();
  });
  it("AR can resolve an alert", async () => {
    show();
    const card = (await screen.findByText("SMS phone looks offline")).closest("li")!;
    fireEvent.click(within(card).getByRole("button", { name: "Resolve" }));
    await waitFor(() =>
      expect(posted[0]).toEqual({ action: "resolve-alert", id: 1, who: "Joanna" }),
    );
  });
  it("resolved alerts say who resolved them", async () => {
    show();
    await screen.findByText("SMS phone looks offline");
    fireEvent.click(screen.getByRole("tab", { name: "Resolved" }));
    expect(await screen.findByText("Twilio balance is low")).toBeTruthy();
    expect(screen.getByText(/Resolved by Mae/)).toBeTruthy();
  });
  it("has only Open and Resolved: the old n8n History tab is gone (Prince, 17 Dec)", async () => {
    show();
    await screen.findByText("SMS phone looks offline");
    expect(screen.getAllByRole("tab").map((t) => t.textContent?.replace(/ \(\d+\)$/, ""))).toEqual([
      "Open",
      "Resolved",
    ]);
    expect(screen.queryByText("Old n8n failure")).toBeNull();
  });
});
