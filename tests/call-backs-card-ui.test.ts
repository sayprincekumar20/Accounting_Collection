// @vitest-environment jsdom
import { afterEach, describe, expect, it, vi } from "vitest";
import { createElement } from "react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { CallBacks } from "../src/components/collections/CallBacks";

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});
const show = () =>
  render(
    createElement(
      QueryClientProvider,
      { client: new QueryClient({ defaultOptions: { queries: { retry: false } } }) },
      createElement(CallBacks),
    ),
  );
const ITEMS = [
  { phone: "639171234567", client_id: "ALPHA CO___1", client_name: "ALPHA CO", calls: 2, last_call_at: "2026-12-18T03:00:00Z", texted: true },
  { phone: "639189999999", client_id: "", client_name: "", calls: 1, last_call_at: "2026-12-18T02:00:00Z", texted: false },
]; // prettier-ignore

describe("To do -> Calls: clients who called back", () => {
  it("lists callers with their number, calls and whether they were texted; unknown numbers say so", async () => {
    let asked = "";
    vi.stubGlobal(
      "fetch",
      vi.fn(async (url: string) => {
        asked = String(url);
        return Response.json({ items: ITEMS });
      }),
    );
    show();
    await screen.findByText("Alpha Co");
    expect(asked).toBe("/api/callbacks");
    expect(screen.getByText(/2 customers called back/)).toBeTruthy();
    expect(screen.getByRole("link", { name: /Alpha Co/ }).getAttribute("href")).toBe(
      "/clients/ALPHA%20CO___1",
    );
    expect(screen.getByText(/\+639171234567 · 2 calls · texted/)).toBeTruthy();
    expect(screen.getByText("Unknown caller")).toBeTruthy();
    expect(screen.getByText(/\+639189999999 · 1 call · not an AR client/)).toBeTruthy();
  });
  it("says nothing when nobody called back", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(async () => Response.json({ items: [] })),
    );
    const { container } = show();
    await new Promise((r) => setTimeout(r, 20));
    expect(container.textContent).toBe("");
  });
  it("Done closes the item, recording who; known clients also have Contact", async () => {
    sessionStorage.setItem("rgf-handler-name", "Joanna");
    let done = false;
    const posts: { url: string; body: unknown }[] = [];
    vi.stubGlobal(
      "fetch",
      vi.fn(async (url: string, init?: RequestInit) => {
        if (init?.method === "POST") {
          posts.push({ url: String(url), body: JSON.parse(String(init.body)) });
          done = true;
          return Response.json({ phone: "639171234567", done_by: "Joanna" });
        }
        return Response.json({ items: done ? [] : ITEMS.slice(0, 1) });
      }),
    );
    show();
    await screen.findByText("Alpha Co");
    expect(screen.getByRole("button", { name: /Contact Alpha Co/ })).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: /Done: Alpha Co/ }));
    await waitFor(() => expect(posts.length).toBe(1));
    expect(posts[0]).toEqual({
      url: "/api/callbacks",
      body: { phone: "639171234567", done_by: "Joanna" },
    });
    await waitFor(() => expect(screen.queryByText("Alpha Co")).toBeNull());
  });
});
