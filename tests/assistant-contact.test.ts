// The assistant contacts one client for AR (Prince, 22 Dec 2026): a text or a Grace call, always after a card that
// says exactly who, how and for how much. 5+ branch accounts must be unlocked first. No real provider is reached.
process.env.CORE_URL = "https://core.example";
process.env.CORE_API_KEY = "core-key";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

const CLIENTS = "rJpqXxmxhqJnlLrJ";
const APPROVALS = "3IvKKI4AwrBlDeOo";
const tables: Record<string, Record<string, unknown>[]> = {};
vi.mock("../src/lib/tables", () => ({
  RECENT_60_DAYS: { sinceDays: 60, dateColumn: "timestamp" },
  fetchAllDataTableRows: async (id: string) => tables[id] ?? [],
  fetchDataTable: async (id: string) => ({ rows: tables[id] ?? [], truncated: false }),
  clearDataTableCache: () => {},
  truncationHeaders: () => ({}),
}));
const { runAction, toolDefinitions } = await import("../src/lib/assistant/registry");
await import("../src/lib/assistant/tools");

const ctx = { userName: "Ana (AR login)", sessionId: "s", page: "/", workingSet: [] as string[] };
const client = (name: string, o: Record<string, unknown> = {}) => ({
  client_id: `${name.toUpperCase()}___a@b.co`,
  client_name: name,
  parent_name: name,
  status: "ACTIVE",
  overdue_total: 1000,
  current_total: 500,
  collection_amount: 1500,
  phone: "639171234567",
  email: "a@b.co",
  sales_team: true,
  branches_data: "[]",
  ...o,
});
const sixBranches = "b1,b2,b3,b4,b5,b6"; // Zoho customer ids

type Preview = {
  warnings: { kind: string; text: string }[];
  total: number;
  phone: string;
  email: string;
};
let preview: Preview;
let sendReply: { status: number; body: unknown } | "timeout";
let sent: { url: string; actor: string; body: Record<string, unknown> }[];

beforeEach(() => {
  for (const k of Object.keys(tables)) delete tables[k];
  tables[CLIENTS] = [client("Acme Foods"), client("Acme Trading"), client("Zed Hotel")];
  preview = { warnings: [], total: 1500, phone: "639171234567", email: "a@b.co" };
  sendReply = {
    status: 200,
    body: { result: "STARTED", message: "Grace is calling the client now.", total: 1500 },
  };
  sent = [];
  vi.stubGlobal(
    "fetch",
    vi.fn(async (url: string, init: RequestInit) => {
      const u = String(url);
      const body = init.body ? JSON.parse(String(init.body)) : {};
      if (u.endsWith("/manual-contact/preview")) {
        const out = (body.excluded_invoices as string[]).includes("N1") ? 1000 : preview.total;
        return Response.json({
          ...preview,
          total: out,
          overdue: 1000,
          contact_person: "Ana Cruz",
          invoices: [
            { number: "O1", balance: 1000, status: "OVERDUE" },
            { number: "N1", balance: 500, status: "CURRENT" },
          ],
        });
      }
      if (u.endsWith("/manual-contact")) {
        sent.push({
          url: decodeURIComponent(u),
          actor: decodeURIComponent(new Headers(init.headers).get("X-Acting-User")!),
          body,
        });
        if (sendReply === "timeout") throw new DOMException("timed out", "TimeoutError");
        return Response.json(sendReply.body, { status: sendReply.status });
      }
      return Response.json({ ok: true, saved: 1 });
    }),
  );
});
afterEach(() => {
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

const ask = (args: Record<string, unknown>) => runAction("contact_client_now", args, ctx);
const confirm = (args: unknown) => runAction("contact_client_now", args, ctx, true);

describe("contact_client_now", () => {
  it("calls nobody before Confirm; the card says who, the number, the amount and what happens", async () => {
    const r = await ask({ client: "Zed", channel: "call" });
    expect(sent).toHaveLength(0);
    const text = r.needsConfirmation!.preview!;
    expect(text).toContain("Grace calls Zed Hotel now");
    expect(text).toContain("639171234567");
    expect(text).toContain("PHP 1,500.00");
    expect(text).toMatch(/not approved for this week/i);
    const done = await confirm(r.needsConfirmation!.args);
    expect(done.ok).toBe(true);
    expect(sent).toHaveLength(1);
    expect(sent[0]!.url).toContain("/v1/clients/ZED HOTEL___a@b.co/manual-contact");
    expect(sent[0]!.actor).toBe("Ana (AR login)");
    expect(sent[0]!.body).toMatchObject({ channel: "voice", confirm_warnings: false });
  });

  it("asks which client when the name fits more than one, never picks one", async () => {
    const r = await ask({ client: "Acme", channel: "sms" });
    expect(r.needsConfirmation).toBeUndefined();
    expect(r.error).toContain("Acme Foods");
    expect(r.error).toContain("Acme Trading");
    expect((await ask({ client: "acme foods", channel: "sms" })).needsConfirmation).toBeTruthy();
  });

  it("5+ branches: refused with the reason and the unlock step until AR unlocks it for this week", async () => {
    tables[CLIENTS] = [client("Big Chain", { branch_customer_ids: sixBranches })];
    const r = await ask({ client: "Big Chain", channel: "call" });
    expect(r.needsConfirmation).toBeUndefined();
    expect(r.error).toMatch(/6 branches/);
    expect(r.error).toMatch(/PDF statement only/);
    expect(r.error).toMatch(/approve_clients.*allow_multibranch/);
    tables[APPROVALS] = [
      {
        company_key: "big chain",
        approved: true,
        approved_at: new Date().toISOString(),
        allow_multibranch: false,
      },
    ];
    expect((await ask({ client: "Big Chain", channel: "call" })).error).toMatch(/locked/i);
    // Approved in this week's window with the unlock.
    vi.useFakeTimers({ now: new Date("2026-12-22T03:00:00Z"), toFake: ["Date"] });
    tables[APPROVALS][0] = {
      ...tables[APPROVALS][0],
      approved_at: "2026-12-22T02:00:00Z",
      allow_multibranch: true,
    };
    expect((await ask({ client: "Big Chain", channel: "call" })).needsConfirmation).toBeTruthy();
  });

  it("the lock is checked again on Confirm", async () => {
    const r = await ask({ client: "Zed", channel: "call" });
    tables[CLIENTS] = [client("Zed Hotel", { branch_customer_ids: sixBranches })];
    const done = await confirm(r.needsConfirmation!.args);
    expect(done.ok).toBe(false);
    expect(sent).toHaveLength(0);
  });

  it("an open promise is on the card and confirmed with it; a new one since the card stops the send", async () => {
    preview.warnings = [{ kind: "promise", text: "Open promise to pay by 2026-12-30" }];
    const r = await ask({ client: "Zed", channel: "sms" });
    expect(r.needsConfirmation!.preview).toContain("Open promise to pay by 2026-12-30");
    await confirm(r.needsConfirmation!.args);
    expect(sent[0]!.body["confirm_warnings"]).toBe(true);

    preview.warnings = [];
    const clean = await ask({ client: "Zed", channel: "sms" });
    preview.warnings = [{ kind: "escalation", text: "Open escalation" }];
    const late = await confirm(clean.needsConfirmation!.args);
    expect(late.error).toMatch(/changed since/i);
    expect(sent).toHaveLength(1);
  });

  it("one card sends once, and an old card in the history sends nothing", async () => {
    const r = await ask({ client: "Zed", channel: "sms" });
    await confirm(r.needsConfirmation!.args);
    expect((await confirm(r.needsConfirmation!.args)).error).toMatch(/already/i);
    expect(sent).toHaveLength(1);

    const old = await ask({ client: "Zed", channel: "sms" });
    vi.useFakeTimers({ now: Date.now() + 16 * 60_000, toFake: ["Date"] });
    expect((await confirm(old.needsConfirmation!.args)).error).toMatch(/expired/i);
    expect(sent).toHaveLength(1);
  });

  it("without a card from the server nothing is sent, even marked as confirmed", async () => {
    const r = await confirm({ client: "Zed Hotel", channel: "call" });
    expect(r.ok).toBe(false);
    expect(sent).toHaveLength(0);
  });

  it("only the overdue invoices when asked", async () => {
    const r = await ask({ client: "Zed", channel: "email", overdue_only: true });
    expect(r.needsConfirmation!.preview).toContain("PHP 1,000.00");
    await confirm(r.needsConfirmation!.args);
    expect(sent[0]!.body["excluded_invoices"]).toEqual(["N1"]);
  });

  it("says why when it cannot: no number, blocked by a guard, or an unknown outcome", async () => {
    preview.phone = "";
    expect((await ask({ client: "Zed", channel: "call" })).error).toMatch(/no mobile number/i);
    preview.phone = "639171234567";
    sendReply = {
      status: 409,
      body: { detail: { code: "KILL", message: "Not sent: the kill switch is on" } },
    };
    const blocked = await confirm(
      (await ask({ client: "Zed", channel: "call" })).needsConfirmation!.args,
    );
    expect(blocked.error).toContain("the kill switch is on");
    sendReply = "timeout";
    const unknown = await confirm(
      (await ask({ client: "Zed", channel: "sms" })).needsConfirmation!.args,
    );
    expect(unknown.error).toMatch(/may have gone out/i);
    expect(unknown.error).toMatch(/before trying again/i);
  });

  it("an account the weekly run never contacts is said on the card", async () => {
    tables[CLIENTS] = [client("Own Shop", { sales_team: false })];
    const r = await ask({ client: "Own Shop", channel: "call" });
    expect(r.needsConfirmation!.preview).toMatch(/owner not in the Sales Team/i);
  });

  it("the model does not see the server's own fields", async () => {
    const def = (await toolDefinitions()).find((t) => t.function.name === "contact_client_now")!;
    const props = (def.function.parameters as { properties: Record<string, unknown> }).properties;
    expect(Object.keys(props).sort()).toEqual(["channel", "client", "overdue_only"]);
  });
});

describe("unlocking a 5+ branch account", () => {
  it("a locked account without a mobile number is told so first, not asked to unlock for nothing", async () => {
    tables[CLIENTS] = [client("Big Chain", { branch_customer_ids: sixBranches, phone: "" })];
    expect((await ask({ client: "Big Chain", channel: "call" })).error).toMatch(
      /no mobile number/i,
    );
  });

  it("the card names the locked accounts, and says the weekly run will contact them too", async () => {
    tables[CLIENTS] = [
      client("Big Chain", { branch_customer_ids: sixBranches }),
      client("Zed Hotel"),
    ];
    const args = { clients: ["Big Chain", "Zed Hotel"], approve: true };
    const locked = await runAction("approve_clients", args, ctx);
    expect(locked.needsConfirmation!.preview).toMatch(/PDF statement only.*Big Chain/);
    const open = await runAction("approve_clients", { ...args, allow_multibranch: true }, ctx);
    expect(open.needsConfirmation!.preview).toMatch(/Unlocks text and call.*Big Chain/);
    expect(open.needsConfirmation!.preview).toMatch(/weekly run/i);
  });
});
