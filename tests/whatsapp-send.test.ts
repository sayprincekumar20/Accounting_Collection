import { afterEach, describe, expect, it, vi } from "vitest";

// A WhatsApp reply typed in the dashboard asks Twilio to report delivery to the backend, and is recorded with Twilio's
// message id, so the conversation can show Delivered or Undelivered (with the reason) instead of always "Sent".
const sent: Record<string, unknown>[] = [];
const recorded: Record<string, unknown>[] = [];
vi.mock("@/lib/twilio-server", () => ({
  sendTwilioWhatsAppMessage: async (o: Record<string, unknown>) => {
    sent.push(o);
    return { sid: "SM123", status: "queued" };
  },
}));
vi.mock("@/lib/reply-record", () => ({
  findRecipientClient: async () => ({ client_id: "ACME___1" }),
  forbidden: (e: string) => new Response(e, { status: 403 }),
  replyMeta: () => ({ clientId: "ACME___1", sentBy: "Prince", draftId: undefined }),
  recordArReply: async (r: Record<string, unknown>) => {
    recorded.push(r);
  },
}));
vi.mock("@/lib/reply-media", () => ({
  replyMediaUrl: () => "",
  validateReplyMediaAttachments: async () => undefined,
}));

type H = { POST: (c: { request: Request }) => Promise<Response> };
const handlers = async () =>
  (
    (await import("../src/routes/api/whatsapp-send")).Route as unknown as {
      options: { server: { handlers: H } };
    }
  ).options.server.handlers;

describe("POST /api/whatsapp-send", () => {
  afterEach(() => {
    sent.length = 0;
    recorded.length = 0;
  });

  it("asks for delivery reports at the backend and records Twilio's id", async () => {
    const req = new Request("https://accounting.example/api/whatsapp-send", {
      method: "POST",
      body: JSON.stringify({ phone: "639171234567", message: "Hello", clientId: "ACME___1" }),
    });
    const res = await (await handlers()).POST({ request: req });
    expect(res.status).toBe(200);
    expect(sent[0]!["statusCallback"]).toBe(
      "https://accounting.example/v1/webhooks/whatsapp/status",
    );
    expect(recorded[0]).toMatchObject({ channel: "whatsapp", external_id: "SM123" });
  });
});
