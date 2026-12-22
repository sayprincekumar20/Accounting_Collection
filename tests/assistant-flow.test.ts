// @vitest-environment jsdom
// The real Assistant component in a simulated browser: attach a list, pick a sheet, review, approve + contact.
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { createElement } from "react";
import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";

vi.mock("@tanstack/react-router", () => ({
  useNavigate: () => vi.fn(),
  useRouterState: ({ select }: { select: (s: unknown) => unknown }) =>
    select({ location: { pathname: "/" } }),
}));

const inv = (n: number) =>
  Array.from({ length: n }, (_, i) => ({
    branch: "Branch " + (i % 2),
    number: "INV-" + i,
    date: "2026-09-01",
    due: i % 3 === 0 ? "2026-12-01" : "2026-10-0" + (1 + (i % 8)),
    amount: 1000,
    balance: 500 + i,
    status: i % 3 === 0 ? "SENT" : "OVERDUE",
    po: "",
    counter: i % 2 ? "2026-10-20" : "",
  }));
const item = (id: string, name: string, o: Record<string, unknown> = {}) => ({
  client_id: id,
  client_name: name,
  parent_name: "",
  contact_person: "Ana",
  email: "a@x.com",
  phone: "639171234567",
  ar_owner: "Dave",
  sales_person: "",
  collection_schedule: "",
  overdue: 1000,
  current: 50,
  total: 1050,
  branch_count: 1,
  multibranch: false,
  approved: false,
  allow_multibranch: false,
  text_this_cycle: false,
  call_this_cycle: false,
  promise_until: "",
  ar_handoff_until: "",
  sales_team: true,
  internal_account: false,
  invoices: inv(6),
  ...o,
});
const items = [
  item("S___1", "Sample Foods Inc."),
  item("D___1", "Demo Meats Corp", { approved: true }),
  item("T___1", "Test Hotel & Resort", { promise_until: "2099-01-01T00:00:00Z" }),
  item("A___1", "Alphalat Balesin Island Club Inc."),
];
vi.mock("@/lib/approvals-data", () => ({
  loadApprovalItems: async () => ({ items, cycle_start: "x" }),
}));
vi.mock("@/lib/tables", () => ({ clearDataTableCache: vi.fn() }));
vi.mock("@/lib/actions", () => ({ approveClients: vi.fn(), contactClients: vi.fn() }));
vi.mock("@/lib/assistant/registry", () => ({ audit: vi.fn() }));

import { Assistant } from "../src/components/assistant/Assistant";
import { reviewStore } from "../src/components/assistant/list-store";
import { buildReview, sanitizeRows } from "../src/lib/assistant/list-server";

// Like Chrome 157+: scroll methods return a Promise (React must never receive it as an effect clean-up).
Element.prototype.scrollIntoView = (() =>
  Promise.resolve()) as unknown as typeof Element.prototype.scrollIntoView;
const XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet";
const fixture = (n: string) => readFileSync(resolve(process.cwd(), "tests/fixtures", n));

let calls: { url: string; body: Record<string, unknown> }[] = [];
let matchFails = false;
let chatEvents: Record<string, unknown>[] | null = null;
let hang = false;
let tamper: ((rows: unknown[]) => unknown[]) | null = null;
const json = (b: unknown, status = 200) =>
  new Response(JSON.stringify(b), { status, headers: { "Content-Type": "application/json" } });

function mount() {
  const view = render(
    createElement(QueryClientProvider, { client: new QueryClient() }, createElement(Assistant)),
  );
  fireEvent.click(screen.getByLabelText("Open the AI assistant"));
  return view;
}
async function attach(container: HTMLElement, name: string, data: Buffer) {
  const input = container.querySelector('input[type="file"]') as HTMLInputElement;
  fireEvent.change(input, { target: { files: [new File([data], name, { type: XLSX })] } });
}

beforeEach(() => {
  localStorage.clear();
  reviewStore.clear();
  calls = [];
  tamper = null;
  matchFails = false;
  chatEvents = null;
  hang = false;
  window.prompt = () => "Tester";
  vi.spyOn(console, "error").mockImplementation(() => {});
  globalThis.fetch = (async (url: string, init?: RequestInit) => {
    const u = String(url);
    const body = init?.body ? (JSON.parse(String(init.body)) as Record<string, unknown>) : {};
    calls.push({ url: u, body });
    if (u.includes("/api/assistant/home"))
      return json({
        today: "x",
        stats: { overdue_accounts: 1, open_escalations: 0, promises_due: 0, workflow_issues: 0 },
        detail: { health: { urgent: 0, warning: 0 } },
        priorities: [],
        health_events: [],
        errors: [],
      });
    if (u.includes("/api/assistant/list-warm")) return json({ ok: true, ms: 5 });
    if (u.includes("/api/assistant/chat") && hang) {
      // Never ends by itself: only the user's Stop (abort) ends it.
      const signal = init?.signal;
      return new Response(
        new ReadableStream({
          start(c) {
            c.enqueue(
              new TextEncoder().encode(
                `data: ${JSON.stringify({ type: "text", delta: "Looking" })}\n\n`,
              ),
            );
            signal?.addEventListener("abort", () =>
              c.error(new DOMException("Aborted", "AbortError")),
            );
          },
        }),
        { status: 200, headers: { "Content-Type": "text/event-stream" } },
      );
    }
    if (u.includes("/api/assistant/chat") && chatEvents)
      return new Response(chatEvents.map((e) => `data: ${JSON.stringify(e)}\n\n`).join(""), {
        status: 200,
        headers: { "Content-Type": "text/event-stream" },
      });
    if (u.startsWith("/api/reminder/preview"))
      return json({
        client: {
          client_id: "C___1",
          client_name: "Demo Meats Corp",
          contact_person: "Ana",
          email: "a@b.co",
          phone: "639170000000",
          overdue: 60,
          current: 0,
          total: 60,
          pdf_generated_date: "",
        },
        blocked: "",
        warnings: [],
        channels: Object.fromEntries(
          ["EMAIL", "SMS", "VIBER", "WHATSAPP"].map((c) => [
            c,
            {
              available: true,
              reason: "",
              attachment: "",
              editable: c !== "WHATSAPP",
              template: {
                subject: c === "EMAIL" ? "Demo_SOA" : "",
                body: `${c} approved template`,
              },
            },
          ]),
        ),
      });
    if (u.includes("/api/assistant/list-match")) {
      if (matchFails) return json({ error: "Failed to match the list" }, 500);
      const r = await buildReview(sanitizeRows(body["rows"]));
      return json({ ...r, rows: tamper ? tamper(r.rows) : r.rows });
    }
    if (u.includes("/api/assistant/contact-list"))
      return json({
        ok: true,
        accepted: [{ client_id: "S___1", client_name: "Sample Foods Inc." }],
        approved: 1,
        rejected: [],
        reply: "Running now",
      });
    return json({}, 404);
  }) as typeof fetch;
});
afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
});

describe("Assistant: contact list flow", () => {
  it("attach -> pick a sheet -> review -> Approve + contact -> started", async () => {
    const { container } = mount();
    await attach(container, "lists.xlsx", fixture("lists.xlsx"));
    await waitFor(() => expect(container.textContent).toContain("sheets with customers"));
    fireEvent.click(screen.getByRole("button", { name: /Review and contact/ }));
    expect(screen.getByRole("button", { name: /^NOTES/ })).toHaveProperty("disabled", true);
    fireEvent.click(screen.getByRole("button", { name: /^ALL/ }));
    await waitFor(() => expect(container.textContent).toContain('Sheet "ALL"'));
    expect(container.textContent).toContain("Sample Foods Inc.");
    expect(container.textContent).toContain("Payment promise until 2099-01-01"); // Test Hotel is blocked
    // Sample Foods needs approval, Demo Meats is approved: both pre-selected
    fireEvent.click(screen.getAllByText("Overview")[0]!);
    expect(container.textContent).toContain("Overdue ·");
    fireEvent.click(screen.getByRole("button", { name: /^Approve \+ contact 2/ }));
    await waitFor(() =>
      expect(container.textContent).toContain("1 will be approved for this week first"),
    );
    fireEvent.click(screen.getByRole("button", { name: "Confirm" }));
    await waitFor(() => expect(container.textContent).toContain("Started for 1 client"));
    const sent = calls.find((c) => c.url.includes("/api/assistant/contact-list"))!;
    expect((sent.body["client_ids"] as string[]).sort()).toEqual(["D___1", "S___1"]);
    expect(sent.body["requested_by"]).toBe("Tester");
  });

  it("a list of wrong names shows 'not found' and the page stays alive", async () => {
    const { container } = mount();
    await attach(container, "wrong.xlsx", fixture("wrong-names.xlsx"));
    await waitFor(() => expect(container.textContent).toContain("What do you want to do?"));
    fireEvent.click(screen.getByRole("button", { name: /Review and contact/ }));
    await waitFor(() => expect(container.textContent).toContain('Sheet "ALL"'));
    expect(container.textContent).toContain("Not found (3)");
    expect(container.textContent).toMatch(/Did you mean:[^]*Alphalat Balesin Island Club Inc\./);
    expect(screen.getByRole("button", { name: /^Contact 0/ })).toHaveProperty("disabled", true);
    expect(screen.queryByRole("alert")).toBeNull();
  });

  it("odd values in the server's answer do not break the review screen", async () => {
    tamper = (rows) =>
      (rows as Record<string, unknown>[]).map((r) => ({
        ...r,
        flags: undefined,
        suggestions: null,
        client: r["client"]
          ? {
              ...(r["client"] as object),
              email: null,
              overdue: "1000",
              current: undefined,
              invoices: undefined,
            }
          : null,
      }));
    const { container } = mount();
    await attach(container, "lists.xlsx", fixture("lists.xlsx"));
    await waitFor(() => expect(container.textContent).toContain("sheets with customers"));
    fireEvent.click(screen.getByRole("button", { name: /Review and contact/ }));
    fireEvent.click(screen.getByRole("button", { name: /^ALL/ }));
    await waitFor(() => expect(container.textContent).toContain("Sample Foods Inc."));
    for (const o of screen.getAllByText("Overview")) fireEvent.click(o);
    expect(container.textContent).toContain("No invoice details on file");
    expect(screen.queryByRole("alert")).toBeNull();
  });

  it("typing a sheet name opens that sheet, like clicking it", async () => {
    const { container } = mount();
    await attach(container, "lists.xlsx", fixture("lists.xlsx"));
    await waitFor(() => expect(container.textContent).toContain("sheets with customers"));
    fireEvent.click(screen.getByRole("button", { name: /Review and contact/ }));
    const box = container.querySelector("textarea") as HTMLTextAreaElement;
    fireEvent.change(box, { target: { value: "dave" } });
    fireEvent.submit(box.closest("form")!);
    await waitFor(() => expect(container.textContent).toContain('Sheet "DAVE"'));
    expect(calls.some((c) => c.url.includes("/api/assistant/chat"))).toBe(false);
  });

  it("the file's sheets and names go to the chat AI with the next question (hidden context)", async () => {
    const { container } = mount();
    await attach(container, "lists.xlsx", fixture("lists.xlsx"));
    await waitFor(() => expect(container.textContent).toContain("sheets with customers"));
    expect(container.textContent).not.toContain("LIST CONTEXT"); // not shown on screen
    const box = container.querySelector("textarea") as HTMLTextAreaElement;
    fireEvent.change(box, { target: { value: "can you show me the names of those clients" } });
    fireEvent.submit(box.closest("form")!);
    await waitFor(() =>
      expect(calls.some((c) => c.url.includes("/api/assistant/chat"))).toBe(true),
    );
    const chat = calls.find((c) => c.url.includes("/api/assistant/chat"))!;
    const sent = JSON.stringify(chat.body["messages"]);
    expect(sent).toContain("[LIST CONTEXT, not shown to the user]");
    expect(sent).toContain('Sheet \\"DAVE\\" (2 customers)');
    expect(sent).toContain("Demo Meats Corp");
  });

  it("after upload it asks what to do, then the sheet: Show the customer list (no lookup)", async () => {
    const { container } = mount();
    await attach(container, "lists.xlsx", fixture("lists.xlsx"));
    await waitFor(() => expect(container.textContent).toContain("What do you want to do?"));
    for (const label of [
      "Review and contact",
      "Show the customer list",
      "Compare amounts with Zoho",
      "Who cannot be contacted",
    ])
      expect(screen.getByRole("button", { name: new RegExp(label) })).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: /Show the customer list/ }));
    await waitFor(() => expect(container.textContent).toContain("which sheet?"));
    fireEvent.click(screen.getByRole("button", { name: /^DAVE/ }));
    await waitFor(() => expect(container.textContent).toContain('Sheet "DAVE": 2 customers'));
    expect(container.querySelector("table")?.textContent).toContain("Demo Meats Corp");
    expect(calls.some((c) => c.url.includes("list-match"))).toBe(false);
  });

  it("Compare amounts with Zoho shows the differences", async () => {
    const { container } = mount();
    await attach(container, "lists.xlsx", fixture("lists.xlsx"));
    await waitFor(() => expect(container.textContent).toContain("What do you want to do?"));
    fireEvent.click(screen.getByRole("button", { name: /Compare amounts with Zoho/ }));
    fireEvent.click(await screen.findByRole("button", { name: /^ALL/ }));
    await waitFor(() => expect(container.textContent).toContain("sheet amounts vs Zoho overdue"));
    expect(container.textContent).toContain("Sample Foods Inc.");
  });

  it("Who cannot be contacted lists the not-found names", async () => {
    const { container } = mount();
    await attach(container, "wrong.xlsx", fixture("wrong-names.xlsx"));
    await waitFor(() => expect(container.textContent).toContain("What do you want to do?"));
    fireEvent.click(screen.getByRole("button", { name: /Who cannot be contacted/ }));
    await waitFor(() => expect(container.textContent).toContain("cannot be contacted as they are"));
    expect(container.textContent).toContain("Not found among clients with an open balance");
  });

  it("Prince's file with 3 hidden sheets: only the visible sheet ALL (3 customers) is used", async () => {
    const { container } = mount();
    await attach(
      container,
      "LIST OF CUSTOMERS - AI FOLLOW UP 1test wrong.xlsx",
      fixture("hidden-sheets.xlsx"),
    );
    await waitFor(() => expect(container.textContent).toContain("What do you want to do?"));
    expect(container.textContent).toContain("1 sheet with customers (ALL 3)");
    expect(container.textContent).toContain("3 hidden sheets were left out (JOANNA, DAVE, GRACE)");
    // one visible sheet: the choice goes straight to it
    fireEvent.click(screen.getByRole("button", { name: /Show the customer list/ }));
    await waitFor(() => expect(container.textContent).toContain('Sheet "ALL": 3 customers'));
    expect(container.textContent).toContain("SHyams ALPHAD");
  });

  it("shows the real processing stages: uploaded, processing, then analysis, results, completed", async () => {
    const { container } = mount();
    await attach(container, "lists.xlsx", fixture("lists.xlsx"));
    await waitFor(() => expect(container.textContent).toContain("What do you want to do?"));
    const steps = container.textContent!;
    expect(steps).toContain("File uploaded");
    expect(steps).toContain("File processing");
    expect(steps).toMatch(/\d+ sheet\(s\), \d+ customers/);
    // the client data starts loading as soon as the file is attached
    expect(calls.some((c) => c.url.includes("/api/assistant/list-warm"))).toBe(true);
    fireEvent.click(screen.getByRole("button", { name: /Review and contact/ }));
    fireEvent.click(screen.getByRole("button", { name: /^ALL/ }));
    await waitFor(() =>
      expect(container.textContent).toMatch(/Completed( in [\d.]+ (s|min))? · show steps/),
    );
    fireEvent.click(screen.getAllByRole("button", { name: /show steps/ }).at(-1)!);
    const list = container.querySelectorAll('ol[aria-label="Processing steps"]');
    const last = list[list.length - 1]!.textContent!;
    for (const s of [
      "File uploaded",
      "File processing",
      "Data analysis",
      "Results being prepared",
      "Completed",
    ])
      expect(last).toContain(s);
    expect(last).toMatch(/\d+ of \d+ matched/);
  });

  it("a failed analysis shows 'Failed' with the reason (no endless spinner)", async () => {
    matchFails = true;
    const { container } = mount();
    await attach(container, "lists.xlsx", fixture("lists.xlsx"));
    await waitFor(() => expect(container.textContent).toContain("What do you want to do?"));
    fireEvent.click(screen.getByRole("button", { name: /Review and contact/ }));
    fireEvent.click(screen.getByRole("button", { name: /^ALL/ }));
    await waitFor(() =>
      expect(container.textContent).toContain("Failed · Failed to match the list"),
    );
    const failed = container.querySelectorAll('li[data-state="failed"]');
    expect([...failed].map((li) => li.textContent)).toEqual(
      expect.arrayContaining([expect.stringContaining("Data analysis")]),
    );
    expect(container.querySelector('li[data-state="active"]')).toBeNull();
  });

  it("when the AI calls prepare_reminder, the reminder composer opens in the chat with the approved template", async () => {
    chatEvents = [
      { type: "tool", id: "prepare_reminder", status: "running" },
      { type: "ui", op: "reminder", client_id: "C___1", channel: "VIBER" },
      { type: "text", delta: "The reminder composer is open." },
      { type: "done" },
    ];
    const { container } = mount();
    const box = container.querySelector("textarea") as HTMLTextAreaElement;
    fireEvent.change(box, { target: { value: "send Demo Meats a Viber reminder" } });
    fireEvent.keyDown(box, { key: "Enter" });
    await waitFor(() =>
      expect(container.querySelector('[aria-label="Reminder composer"]')).toBeTruthy(),
    );
    await waitFor(() =>
      expect((screen.getByLabelText("Message") as HTMLTextAreaElement).value).toBe(
        "VIBER approved template",
      ),
    );
    expect(screen.getByRole("radio", { name: "Viber" }).getAttribute("aria-checked")).toBe("true");
  });

  it("a page can open the assistant with a question (Diagnose with AI)", async () => {
    chatEvents = [{ type: "text", delta: "Diagnosing." }, { type: "done" }];
    mount();
    window.dispatchEvent(
      new CustomEvent("rgf-assistant-ask", {
        detail: { text: "Diagnose system notification SYSTEM-20261118-070033" },
      }),
    );
    await waitFor(() =>
      expect(calls.some((c) => c.url.includes("/api/assistant/chat"))).toBe(true),
    );
    const chat = calls.find((c) => c.url.includes("/api/assistant/chat"))!;
    expect(JSON.stringify(chat.body["messages"])).toContain(
      "Diagnose system notification SYSTEM-20261118-070033",
    );
  });

  it("explains a file that is not Excel or CSV", async () => {
    const { container } = mount();
    const input = container.querySelector('input[type="file"]') as HTMLInputElement;
    fireEvent.change(input, { target: { files: [new File(["x"], "list.pdf")] } });
    await waitFor(() => expect(container.textContent).toContain("Excel (.xlsx) or CSV"));
  });

  const askBox = (container: HTMLElement, text: string) => {
    const box = container.querySelector("textarea") as HTMLTextAreaElement;
    fireEvent.change(box, { target: { value: text } });
    fireEvent.keyDown(box, { key: "Enter" });
  };

  it("says so when the answer was cut off (the stream ended without done)", async () => {
    chatEvents = [{ type: "text", delta: "Total overdue is" }];
    const { container } = mount();
    askBox(container, "total overdue?");
    await waitFor(() => expect(container.textContent).toContain("The answer was cut off"));
  });

  it("the confirmation card shows what the server will change", async () => {
    chatEvents = [
      {
        type: "confirm",
        id: "approve_clients",
        args: { clients: ["Siargao Inn___s@x.co"], approve: true },
        description: "Approve clients",
        preview: "Approve 1 client: Siargao Inn\nNot found: Nobody",
      },
      { type: "done" },
    ];
    const { container } = mount();
    askBox(container, "approve Inn and Nobody");
    await waitFor(() => expect(container.textContent).toContain("Approve 1 client: Siargao Inn"));
    expect(container.textContent).toContain("Not found: Nobody");
  });

  it("Stop ends a slow answer and frees the box", async () => {
    hang = true;
    const { container } = mount();
    askBox(container, "slow question");
    const stop = await screen.findByRole("button", { name: "Stop" });
    fireEvent.click(stop);
    await waitFor(() => expect(container.textContent).toContain("Stopped."));
    expect(screen.queryByRole("button", { name: "Stop" })).toBeNull();
  });
});
