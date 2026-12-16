// @vitest-environment jsdom
import { afterEach, describe, expect, it, vi } from "vitest";
import { createElement } from "react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, render, screen } from "@testing-library/react";
import { CallFollowUps } from "../src/components/collections/CallFollowUps";

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});
const show = () =>
  render(
    createElement(
      QueryClientProvider,
      { client: new QueryClient({ defaultOptions: { queries: { retry: false } } }) },
      createElement(CallFollowUps),
    ),
  );

describe("Overview: call follow-ups", () => {
  it("lists clients Grace could not reach, calmly, with a way to open each", async () => {
    let asked = "";
    vi.stubGlobal(
      "fetch",
      vi.fn(async (url: string) => {
        asked = String(url);
        return Response.json({
          items: [
            {
              client_id: "ALPHA CO___1",
              client_name: "ALPHA CO",
              call_followup: { since: "2026-12-11T06:00:00Z" },
            },
          ],
          counts: { followup: 1 },
        });
      }),
    );
    show();
    await screen.findByText("Alpha Co");
    expect(asked).toBe("/api/conversations?state=followup");
    expect(screen.getByText(/Grace tried calling these customers twice/)).toBeTruthy();
    expect(screen.getByRole("link", { name: /Alpha Co/ }).getAttribute("href")).toBe(
      "/clients/ALPHA%20CO___1",
    );
    expect(screen.queryByText(/escalat/i)).toBeNull();
  });
  it("shows only clients with an open call follow-up, never the test account, with when and how Grace tried", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(async () =>
        Response.json({
          items: [
            { client_id: "ALPHA CO___1", client_name: "ALPHA CO", call_followup: { since: "2026-12-16T06:00:00Z", contact_number: "639171234567", attempts: [{ at: "2026-12-16T04:00:00Z" }, { at: "2026-12-16T06:00:00Z" }] } },
            { client_id: "BETA CO___2", client_name: "BETA CO", call_followup: null },
            { client_id: "ZOHO FORM TEST ACCOUNT___3", client_name: "ZOHO FORM TEST ACCOUNT", call_followup: { since: "2026-12-16T06:00:00Z" } },
          ],
        }),
      ),
    ); // prettier-ignore
    show();
    await screen.findByText("Alpha Co");
    expect(screen.queryByText("Beta Co")).toBeNull();
    expect(screen.queryByText(/test account/i)).toBeNull();
    expect(screen.getByText(/1 customer to try by phone/)).toBeTruthy();
    expect(screen.getByText(/2 calls · 639171234567/)).toBeTruthy();
  });
  it("says nothing when there is no one to follow up", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(async () => Response.json({ items: [], counts: { followup: 0 } })),
    );
    const { container } = show();
    await new Promise((r) => setTimeout(r, 20));
    expect(container.textContent).toBe("");
  });
});
