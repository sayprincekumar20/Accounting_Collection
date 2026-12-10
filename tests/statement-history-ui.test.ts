// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it } from "vitest";
import { createElement } from "react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { StatementHistory } from "../src/components/collections/StatementHistory";

const ID = "A___x";
const row = (id: number, version: number, extra: Record<string, unknown> = {}) => ({
  id, client_id: ID, version, confirmed_by: "Prince", confirmed_at: "2026-12-09T01:34:00Z", total: "12,000.00",
  invoice_numbers: ["SI-1", "SI-2"], source: "approval", drive_file_id: "", ...extra,
}); // prettier-ignore

let mode = "n8n";
let latest: Record<string, unknown>[] = [];
let history: Record<string, unknown>[] = [];

beforeEach(() => {
  mode = "n8n";
  latest = [];
  history = [];
  globalThis.fetch = (async (url: string) => {
    const u = String(url);
    if (u.startsWith("/api/statements?history="))
      return new Response(JSON.stringify({ items: history }), { status: 200 });
    if (u === "/api/statements")
      return new Response(JSON.stringify({ mode, latest }), { status: 200 });
    return new Response("{}", { status: 404 });
  }) as typeof fetch;
});
afterEach(() => cleanup());

const mount = () =>
  render(
    createElement(
      QueryClientProvider,
      { client: new QueryClient() },
      createElement(StatementHistory, {
        clientId: ID,
        fileId: "drive-old",
        at: "2026-12-09T01:34:00Z",
      }),
    ),
  );

describe("Statement PDFs the client was sent", () => {
  it("while statements are on n8n it keeps the old single Drive link", async () => {
    mount();
    expect(await screen.findByText(/Statement PDF/)).toBeTruthy();
    expect(screen.queryByText("Past statements")).toBeNull();
  });

  it("in core with no statement yet it still shows the old link, so nothing disappears", async () => {
    mode = "core";
    mount();
    expect(await screen.findByText(/Statement PDF/)).toBeTruthy();
  });

  it("in core it shows the PDF made at approval: version, invoice count and the Drive copy", async () => {
    mode = "core";
    latest = [row(7, 3, { drive_file_id: "d1" })];
    mount();
    const link = await screen.findByText(/Statement v3/);
    expect(link.textContent).toContain("2 invoices");
    expect(link.closest("a")?.getAttribute("href")).toBe("/api/statements?file=7");
    expect(link.closest("a")?.getAttribute("target")).toBe("_blank"); // a preview in a new tab
    expect(screen.getByText("Drive").getAttribute("href")).toContain("/d/d1/");
    expect(screen.queryByText(/Statement PDF/)).toBeNull();
  });

  it("'Past statements' lists the earlier PDFs the client received, newest first, without repeating the latest", async () => {
    mode = "core";
    latest = [row(7, 3)];
    history = [row(7, 3), row(5, 2), row(2, 1, { source: "confirm" })];
    mount();
    fireEvent.click(await screen.findByText("Past statements"));
    expect(await screen.findByText(/Statement v2/)).toBeTruthy();
    expect(screen.getByText(/Statement v1/)).toBeTruthy();
    expect(screen.getAllByText(/Statement v3/)).toHaveLength(1);
    expect(screen.getByText(/confirmed by Prince/)).toBeTruthy();
  });
});
