import { createFileRoute } from "@tanstack/react-router";
import { MessagesInbox } from "./conversations";

// WhatsApp: the Messages inbox opened on the WhatsApp channel. Conversations come from the new backend (messages it
// sent and received through Twilio); replies inside the client's 24-hour window are free text, otherwise the
// approved template with the statement PDF. No n8n.
export const Route = createFileRoute("/whatsapp")({
  head: () => ({
    meta: [
      { title: "WhatsApp Inbox | Rare Global Food Finance Hub" },
      { property: "og:title", content: "WhatsApp Inbox | Rare Global Food Finance Hub" },
    ],
  }),
  component: () => <MessagesInbox initialChannel="whatsapp" />,
});
