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
let received: Record<string, unknown>[] = [];
let history: Record<string, unknown>[] = [];

beforeEach(() => {
  mode = "n8n";
  latest = [];
  received = [];
  history = [];
  globalThis.fetch = (async (url: string) => {
    const u = String(url);
    if (u.startsWith("/api/statements?history="))
      return new Response(JSON.stringify({ items: history }), { status: 200 });
    if (u === "/api/statements")
      return new Response(JSON.stringify({ mode, latest, received }), { status: 200 });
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

  it("in core it shows only the latest statement the customer received, as a preview", async () => {
    mode = "core";
    latest = [row(9, 4)]; // built at this week's approval, not sent yet: not shown
    received = [row(7, 3, { channel: "email", sent_at: "2026-12-10T01:05:00Z" })];
    mount();
    const link = await screen.findByText(/Statement received: v3/);
    expect(link.textContent).toContain("via Email");
    expect(link.closest("a")?.getAttribute("href")).toBe("/api/statements?file=7");
    expect(link.closest("a")?.getAttribute("target")).toBe("_blank");
    expect(screen.queryByText(/v4/)).toBeNull();
    expect(screen.queryByText(/Statement PDF/)).toBeNull(); // not the old 'latest built' Drive link
    expect(screen.queryByText("Past statements")).toBeNull();
  });

  it("in core, a customer that has not received a statement says so", async () => {
    mode = "core";
    latest = [row(9, 4)];
    mount();
    expect(await screen.findByText("No statement sent yet")).toBeTruthy();
    expect(screen.queryByText(/Statement PDF/)).toBeNull();
  });
});
