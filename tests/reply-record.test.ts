import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

// AR replies go only to a phone or email on file for a client (email also to @rareglobalfood.com), and every sent
// reply is recorded in the client's conversation with who sent it. No real data, no network.
const CLIENTS = "rJpqXxmxhqJnlLrJ";
const tables: Record<string, Record<string, unknown>[]> = {};
vi.mock("../src/lib/n8n-datatable", () => ({
  fetchAllDataTableRows: async (id: string) => tables[id] ?? [],
}));
vi.mock("../src/lib/env", () => ({ getEnv: async (k: string) => process.env[k] }));
const provider = vi.fn(async () => ({ id: "tr-1" }));
let providerFails = false;
vi.mock("../src/lib/telerivet-server", () => ({
  sendTelerivetMessage: async (a: unknown) => {
    if (providerFails) throw new Error("Telerivet said no");
    return provider(a);
  },
}));
vi.mock("../src/lib/gmail-server", async (orig) => ({
  ...(await orig<object>()),
  sendGmailReply: async (a: unknown) => provider(a),
}));

const CORE = "https://core.example";
let coreCalls: { url: string; body: Record<string, unknown> }[] = [];
let coreDown = false;

beforeEach(() => {
  provider.mockClear();
  providerFails = false;
  coreDown = false;
  coreCalls = [];
  process.env["CORE_URL"] = CORE;
  process.env["CORE_API_KEY"] = "k";
  process.env["TELERIVET_SMS_PHONE_ID"] = "PN1";
  tables[CLIENTS] = [
    {
      client_id: "ZOHO FORM TEST ACCOUNT___1",
      phone: "+63 917 123 4567",
      email: "pk@client.co, ap@client.co",
    },
    { client_id: "Cavallino Inc.___2", phone: "09171234567", email: "cava@x.co" },
    { client_id: "Other Co___3", phone: "09998887777", email: "other@x.co" },
  ];
  vi.stubGlobal(
    "fetch",
    vi.fn(async (url: string, init?: RequestInit) => {
      if (String(url).startsWith(CORE)) {
        if (coreDown) throw new Error("connect ECONNREFUSED");
        coreCalls.push({ url: String(url), body: JSON.parse(String(init?.body ?? "{}")) });
        return Response.json({ id: 1 }, { status: 201 });
      }
      throw new Error("unexpected fetch " + url);
    }),
  );
});
afterEach(() => vi.unstubAllGlobals());

type Handler = (ctx: { request: Request }) => Promise<Response>;
const post = async (path: string, body: unknown) =>
  (
    (await import(`../src/routes/api/${path}.ts`)).Route as unknown as {
      options: { server: { handlers: Record<string, Handler> } };
    }
  ).options.server.handlers["POST"]!({
    request: new Request("https://dash.example/x", {
      method: "POST",
      body: JSON.stringify(body),
      headers: { "content-type": "application/json" },
    }),
  });

describe("findRecipientClient", () => {
  it("matches a phone by its last 10 digits inside the client's own company", async () => {
    const { findRecipientClient } = await import("../src/lib/reply-record");
    expect(
      await findRecipientClient({ clientId: "ZOHO FORM TEST ACCOUNT___9", phone: "0917-123-4567" }),
    ).toEqual({
      client_id: "ZOHO FORM TEST ACCOUNT___9",
    });
    expect(
      await findRecipientClient({ clientId: "Other Co___3", phone: "09171234567" }),
    ).toHaveProperty("error");
  });
  it("a phone shared by two companies with no client named is allowed but not recorded", async () => {
    const { findRecipientClient } = await import("../src/lib/reply-record");
    expect(await findRecipientClient({ phone: "09171234567" })).toEqual({ client_id: "" });
    expect(await findRecipientClient({ phone: "09998887777" })).toEqual({
      client_id: "Other Co___3",
    });
  });
  it("email: every address on file or internal", async () => {
    const { findRecipientClient } = await import("../src/lib/reply-record");
    expect(
      await findRecipientClient({ emails: ["AP@client.co", "joanna@rareglobalfood.com"] }),
    ).toEqual({ client_id: "ZOHO FORM TEST ACCOUNT___1" });
    expect(
      await findRecipientClient({ emails: ["pk@client.co", "boss@gmail.com"] }),
    ).toHaveProperty("error");
    expect(await findRecipientClient({ emails: ["pk@client.co", "cava@x.co"] })).toHaveProperty(
      "error",
    );
  });
});

describe("send routes", () => {
  it("SMS to a number on file is sent and recorded with who sent it", async () => {
    const r = await post("sms-send", {
      phone: "09998887777",
      message: "Hi, noted",
      clientId: "Other Co___3",
      sent_by: "Joanna",
    });
    expect(r.status).toBe(200);
    expect(provider).toHaveBeenCalledOnce();
    const rec = coreCalls.find((c) => c.url.endsWith("/messages"))!;
    expect(rec.url).toBe(`${CORE}/v1/clients/Other%20Co___3/messages`);
    expect(rec.body).toMatchObject({
      channel: "sms",
      direction: "out",
      author: "ar",
      source: "ar",
      sent_by: "Joanna",
      body: "Hi, noted",
    });
  });
  it("SMS to an unknown number is refused and the provider is not called", async () => {
    const r = await post("sms-send", { phone: "09170000000", message: "hi" });
    expect(r.status).toBe(403);
    expect(provider).not.toHaveBeenCalled();
  });
  it("an email with a cc outside the client and the company is refused", async () => {
    const r = await post("gmail-send", {
      to: "pk@client.co",
      cc: "someone@gmail.com",
      subject: "Re: SOA",
      message: "hi",
      mode: "reply",
      threadId: "t1",
    });
    expect(r.status).toBe(403);
    expect(provider).not.toHaveBeenCalled();
  });
  it("the reply is still sent when the backend cannot record it", async () => {
    coreDown = true;
    const r = await post("sms-send", { phone: "09998887777", message: "hi", sent_by: "Joanna" });
    expect(r.status).toBe(200);
    expect(provider).toHaveBeenCalledOnce();
  });
  it("a provider failure returns the error and records nothing", async () => {
    providerFails = true;
    const r = await post("sms-send", { phone: "09998887777", message: "hi" });
    expect(r.status).toBe(500);
    expect(coreCalls).toHaveLength(0);
  });
  it("a reply started from an AI draft marks that draft sent", async () => {
    await post("sms-send", { phone: "09998887777", message: "hi", sent_by: "Joanna", draft_id: 7 });
    const review = coreCalls.find((c) => c.url.endsWith("/v1/agent/drafts/7/review"))!;
    expect(review.body).toEqual({ status: "sent" });
  });
});
